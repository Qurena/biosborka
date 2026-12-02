"""Офлайн-тесты ядра радара: события, склейка, скоринг, рынок, сравнение срезов."""

from datetime import date

from app.radar import dossier, entities, market, scoring, snapshot
from app.radar.events import classify_stop, ctgov_events, openfda_events, phase_label

START, END = date(2026, 11, 1), date(2026, 11, 28)


def study(
    nct,
    interventions,
    *,
    phases=("PHASE2",),
    status="RECRUITING",
    why=None,
    first_post="2026-11-10",
    start=("2026-11-15", "ACTUAL"),
    results=None,
    last_update="2026-11-20",
    conditions=("Pancreatic Cancer",),
    sponsor="Acme Bio",
    countries=("United States", "China"),
    allocation="RANDOMIZED",
    enrollment=120,
):
    st = {
        "overallStatus": status,
        "studyFirstSubmitDate": "2026-11-01",
        "studyFirstPostDateStruct": {"date": first_post},
        "startDateStruct": {"date": start[0], "type": start[1]},
        "primaryCompletionDateStruct": {"date": "2028-01", "type": "ESTIMATED"},
        "lastUpdatePostDateStruct": {"date": last_update},
    }
    if why:
        st["whyStopped"] = why
    if results:
        st["resultsFirstPostDateStruct"] = {"date": results}
    return {
        "record": {
            "protocolSection": {
                "identificationModule": {"nctId": nct, "briefTitle": f"Study {nct}"},
                "statusModule": st,
                "sponsorCollaboratorsModule": {
                    "leadSponsor": {"name": sponsor, "class": "INDUSTRY"}
                },
                "conditionsModule": {"conditions": list(conditions)},
                "designModule": {
                    "phases": list(phases),
                    "designInfo": {"allocation": allocation},
                    "enrollmentInfo": {"count": enrollment},
                },
                "armsInterventionsModule": {"interventions": interventions},
                "contactsLocationsModule": {"locations": [{"country": c} for c in countries]},
            },
            "hasResults": bool(results),
        },
        "fetched_at": "2026-11-28T10:00:00+00:00",
        "content_hash": nct,
    }


def drug(name, other=(), kind="DRUG"):
    return {"type": kind, "name": name, "otherNames": list(other)}


def test_phase_labels_keep_combined_phases():
    assert phase_label(["PHASE1", "PHASE2"]) == "Phase 1/2"
    assert phase_label(["PHASE2", "PHASE3"]) == "Phase 2/3"
    assert phase_label(["EARLY_PHASE1"]) == "Phase 1 (early)"


def test_stop_reason_classification_safety_first():
    assert classify_stop("Terminated due to safety concerns and business decision") == "safety"
    assert classify_stop("Sponsor decision: portfolio prioritization") == "business"
    assert classify_stop("Lack of funding") == "business"
    assert classify_stop("Business decision; not related to safety") == "business"
    assert classify_stop("Strategic reasons, no safety concerns") == "business"
    assert classify_stop("Futility at interim analysis") == "efficacy"
    assert classify_stop("Slow enrollment") == "enrollment"
    assert classify_stop(None) == "unknown"


def test_ctgov_events_three_dates_and_types():
    evs = ctgov_events(study("NCT1", [drug("ZL-2207")], results="2026-11-25"), START, END)
    types = {e.type for e in evs}
    assert {"trial_registered", "enrollment_started", "results_posted"} <= types
    reg = next(e for e in evs if e.type == "trial_registered")
    assert reg.event_date == "2026-11-01"  # дата события (подача)
    assert reg.source.published_at == "2026-11-10"  # дата публикации
    assert reg.source.fetched_at.startswith("2026-11-28")  # дата загрузки
    assert reg.countries == ["CN", "US"]


def test_events_outside_period_are_ignored_and_placebo_dropped():
    raw = study(
        "NCT2",
        [drug("Placebo"), drug("XB-101")],
        first_post="2025-01-01",
        start=("2025-02", "ACTUAL"),
    )
    evs = ctgov_events(raw, START, END)
    assert evs == []


def test_entity_resolution_merges_codes_names_and_dictionary():
    raws = [
        study("NCT10", [drug("AMG 510", other=["sotorasib"])]),
        study("NCT11", [drug("Sotorasib tablets")]),
        study("NCT12", [drug("AMG-510 + Pembrolizumab")]),
        study("NCT13", [drug("Placebo"), drug("XYZ-9", kind="BIOLOGICAL")]),
    ]
    evs = [e for r in raws for e in ctgov_events(r, START, END)]
    cands, _ = entities.resolve(evs, alias_groups=entities.load_alias_dictionary(), known=set())
    by_name = {c.name: c for c in cands}
    soto = by_name["sotorasib"]
    assert set(soto.trial_ids) == {"NCT10", "NCT11", "NCT12"}
    assert any("otherNames" in m["why"] or "словарь" in m["why"] for m in soto.merge_evidence)
    assert "pembrolizumab" in by_name  # комбинация разбита на компоненты
    assert not any("placebo" in c.name for c in cands)


def test_chinese_and_japanese_names_resolve_via_dictionary():
    groups = entities.load_alias_dictionary()
    uf = entities.UnionFind()
    for g in groups:
        for other in g[1:]:
            uf.union(entities.key(g[0]), entities.key(other))
    assert uf.find(entities.key("ソトラシブ")) == uf.find(entities.key("AMG510"))
    assert uf.find(entities.key("帕博利珠单抗")) == uf.find(entities.key("MK 3475"))


def test_modality_and_area_guess():
    assert entities.guess_modality(["ciltacabtagene autoleucel"], set()) == "cell_gene"
    assert entities.guess_modality(["ivonescimab"], {"BIOLOGICAL"}) == "antibody"
    assert entities.guess_modality(["casdozokitug"], {"DRUG"}) == "antibody"
    assert entities.guess_modality(["TSR-022"], {"DRUG"}, "an anti-TIM-3 antibody") == "antibody"
    assert entities.guess_modality(["ZL-2207"], {"DRUG"}) == "unknown"  # не выдумываем
    assert (
        entities.guess_modality(["ZL-2207"], {"DRUG"}, "an oral small-molecule KRAS G12D inhibitor")
        == "small_molecule"
    )
    assert (
        entities.guess_modality(["IBI-356"], {"DRUG"}, "a humanized monoclonal antibody")
        == "antibody"
    )
    assert entities.guess_areas(["Non-small Cell Lung Cancer"]) == ["oncology"]


def _scored(raws, ctx=None):
    evs = [e for r in raws for e in ctgov_events(r, START, END)]
    cands, _ = entities.resolve(evs, alias_groups=[], known=set())
    scores = scoring.score_all(cands, {e.id: e for e in evs}, rf_context=ctx or {})
    return {c.name: (c, scores[c.id]) for c in cands}


def test_business_stop_recommends_licensing_and_safety_stop_deprioritises():
    res = _scored(
        [
            study(
                "NCT20",
                [drug("TK-3381", kind="BIOLOGICAL")],
                status="TERMINATED",
                why="Business decision; not related to safety",
                results="2026-11-21",
            ),
            study("NCT21", [drug("GLX-58")], status="TERMINATED", why="Hepatotoxicity (safety)"),
        ]
    )
    tk = res["TK-3381"][1]
    assert tk["action"] == "лицензирование"
    # остановка доступность прав не подтверждает (R02): права не оценены, нужна проверка
    # остановка права не подтверждает: у отраслевого спонсора остаётся «нужна лицензия» (0,4)
    assert tk["axes"]["rights"]["value"] in (None, 0.4)
    assert any(x["route"] == "лицензирование" and x["kind"] == "check" for x in tk["constraints"])
    assert "правообладател" in tk["main_reason"]
    glx = res["GLX-58"][1]
    assert glx["action"] == "снизить приоритет" and glx["priority"] == 0.0


def test_missing_data_is_not_zero_but_lowers_coverage():
    res = _scored([study("NCT30", [drug("QQ-77")])])
    s = res["QQ-77"][1]
    assert s["axes"]["rf_need"]["value"] is None
    assert s["coverage"] < 1.0 and s["score"] > 0
    cid = res["QQ-77"][0].id
    full = _scored(
        [study("NCT30", [drug("QQ-77")])], ctx={cid: {"unmet_need": 0.9, "rights_score": 0.7}}
    )
    key = next(iter(full))
    assert full[key][1]["coverage"] > s["coverage"]  # ручной контекст РФ закрывает оси


def test_market_matches_case_example():
    p = market.MarketParams(
        cohort=1000,
        line_biomarker_share=1.0,
        access_share=0.6,
        uptake_share=0.2,
        duration_months=6,
        packs_per_month=1,
        net_price_rub=40000,
        launch_year=2028,
        ramp=[1.0],
    )
    y = market.forecast(p, years=1)["years"][0]
    assert y["packs"] == 720 and y["revenue_rub"] == 28_800_000


def test_market_monthly_mode_has_continuing_patients_and_scenarios_order():
    p = market.MarketParams(
        cohort=1200,
        line_biomarker_share=0.5,
        access_share=0.5,
        uptake_share=0.4,
        duration_months=12,
        packs_per_month=1,
        net_price_rub=50000,
        launch_year=2029,
        mode="monthly",
    )
    sc = market.scenarios(p, years=3)
    assert sc["low"]["launch_year"] == 2030
    assert (
        sc["low"]["total_revenue_rub"]
        < sc["base"]["total_revenue_rub"]
        < sc["high"]["total_revenue_rub"]
    )
    assert sc["base"]["years"][1]["avg_continuing_patients"] > 0


def test_snapshot_diff_reports_causing_event():
    def snap(events, cands, release):
        return {"label": "x", "events": events, "candidates": cands, "release": release}

    ev = {
        "id": "e2",
        "type": "results_posted",
        "title": "Results",
        "event_date": "2026-11-20",
        "source": {"url": "https://clinicaltrials.gov/study/NCT1"},
    }
    old = snap(
        {},
        {
            "a": {
                "name": "a",
                "event_ids": ["e1"],
                "score": {"priority": 40.0, "action": "наблюдать"},
            }
        },
        [],
    )
    new = snap(
        {"e2": ev},
        {
            "a": {
                "name": "a",
                "event_ids": ["e1", "e2"],
                "score": {"priority": 55.0, "action": "лицензирование"},
            }
        },
        ["a"],
    )
    d = snapshot.diff(old, new)
    assert d["new_in_release"] == ["a"]
    ch = d["candidates"][0]
    assert ch["delta"] == 15.0 and ch["caused_by"][0]["id"] == "e2"


def test_openfda_approval_event():
    raw = {
        "kind": "approval",
        "fetched_at": "2026-11-28T00:00:00+00:00",
        "content_hash": "h",
        "application": {
            "application_number": "NDA219999",
            "sponsor_name": "Acme",
            "products": [{"brand_name": "NEWDRUG", "active_ingredients": [{"name": "NEWTINIB"}]}],
        },
        "submission": {
            "submission_type": "ORIG",
            "submission_number": "1",
            "submission_status": "AP",
            "submission_status_date": "20261105",
            "submission_class_code": "TYPE 1",
        },
    }
    ev = openfda_events(raw)[0]
    assert ev.type == "approval" and ev.event_date == "2026-11-05"
    assert "NEWTINIB" in ev.interventions and ev.countries == ["US"]


def test_dossier_lists_gaps_when_no_rf_context():
    raws = [study("NCT40", [drug("ZL-2207")], results="2026-11-25")]
    evs = [e for r in raws for e in ctgov_events(r, START, END)]
    cands, _ = entities.resolve(evs, alias_groups=[], known=set())
    scores = scoring.score_all(cands, {e.id: e for e in evs})
    snap = {
        "label": "t",
        "period": {},
        "run_at": "now",
        "events": {e.id: e.to_dict() for e in evs},
        "candidates": {c.id: {**c.to_dict(), "score": scores[c.id]} for c in cands},
    }
    doc = dossier.build(snap, cands[0].id)
    assert any("ГРЛС" in g for g in doc["gaps"])
    md = dossier.to_markdown(doc)
    assert "NCT40" in md and "Решение" in md and "Автоматическая гипотеза" in md


def test_team_route_overrides_auto_route_and_texts_are_plain():
    raws = [study("NCT70000001", [drug("ZZ-901")], phases=("PHASE2",), results="2026-11-12")]
    cand, auto = next(iter(_scored(raws).values()))
    assert "rf_need" not in auto["main_risk"] and "—" not in auto["main_reason"]
    assert auto["main_reason"].endswith(".") and auto["revision_trigger"].startswith("Вернёмся")
    ctx = {cand.id: {"team_route": "наблюдать", "team_reason": "Мы советуем ждать."}}
    _, t = next(iter(_scored(raws, ctx).values()))
    assert t["action"] == "наблюдать" and t["main_reason"] == "Мы советуем ждать."
    if auto["action"] != "наблюдать":
        assert t["auto_action"] == auto["action"]
