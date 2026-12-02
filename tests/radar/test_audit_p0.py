"""Регрессия P0 по аудиту Андрея (03_TRACKER, R01–R05): склейка, причины остановки,
экономика кандидата, компараторы, ограничения маршрутов. Тесты описывают исправленное
поведение; на базе 0436711 они красные."""

import csv
import random
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from app.radar import case_reference, entities, pharmacoecon, recalc, scale, scoring
from app.radar.events import ctgov_events, interpret_stop
from tests.radar.test_radar_core import drug, study

START, END = date(2026, 10, 1), date(2026, 11, 28)
FIX = Path(__file__).parent / "fixtures_stop_labels_B.csv"


def _resolve(raws, aliases=None):
    evs = [e for r in raws for e in ctgov_events(r, START, END)]
    cands, review = entities.resolve(evs, alias_groups=aliases or [], known=set())
    return evs, {c.id: c for c in cands}, review


# ---------------- R01 · склейка ----------------


def eo4010():
    return study(
        "NCT05589597",
        [drug("EO4010", ["Nivolumab", "Bevacizumab"])],
        status="TERMINATED",
        results="2026-11-10",
        why="Sponsor decision to stop recruitment in context of overall EO4010 "
        "development goals. Stop of recruitment was not related to any safety "
        "concern",
    )


def test_r01_combination_other_names_stay_three_substances():
    evs, cands, _ = _resolve([eo4010()])
    assert {"EO4010", "nivolumab", "bevacizumab"} <= set(cands)
    assert "nivolumab" not in [a.lower() for a in cands["EO4010"].aliases]
    ev = next(e for e in evs if e.type == "results_posted")
    assert set(ev.candidate_ids) == {"EO4010", "bevacizumab", "nivolumab"}
    assert ev.details["co_administered"] == {"EO4010": ["bevacizumab", "nivolumab"]}


def test_r01_true_code_alias_still_merges():
    _, cands, _ = _resolve([study("NCT1", [drug("CC-94676", ["BMS-986365"])])])
    assert len(cands) == 1 and {"BMS-986365", "CC-94676"} <= set(next(iter(cands.values())).aliases)


def test_r01_two_inns_via_alias_go_to_review_queue():
    raws = [
        study("NCT2", [drug("apatinib", ["pembrolizumab"])]),
        study("NCT3", [drug("pembrolizumab")]),
    ]
    _, cands, review = _resolve(raws)
    assert "pembrolizumab" not in cands["apatinib"].aliases
    assert any(r["kind"] == "conflict" for r in review)


def test_r01_permutation_keeps_composition_and_flags():
    raws = [eo4010(), study("NCT4", [drug("EO4010")]), study("NCT5", [drug("ZX-1 + EO4010")])]
    evs = [e for r in raws for e in ctgov_events(r, START, END)]
    out = []
    for seed in (1, 2, 3):
        shuffled = list(evs)
        random.Random(seed).shuffle(shuffled)
        cands, _ = entities.resolve(shuffled, alias_groups=[], known=set())
        out.append(sorted((c.id, tuple(c.aliases), c.combination_only) for c in cands))
    assert out[0] == out[1] == out[2]
    eo = next(x for x in out[0] if x[0] == "EO4010")
    assert eo[2] is False  # есть монотерапия — не «только в комбинации»


def test_r01_targets_and_cell_doses_are_not_candidates():
    for name in ("CD123", "PD-1", "1.0 × 10^6 cells", "2e8 cells/kg", "anti-VEGF"):
        assert entities.is_non_drug(name), name
    assert not entities.is_non_drug("AMG 510") and not entities.is_non_drug("tislelizumab")


def test_r01_cjk_aliases_resolve_and_unknown_does_not():
    cands = {
        "tislelizumab": {"name": "tislelizumab", "aliases": ["替雷利珠单抗"]},
        "adagrasib": {"name": "adagrasib", "aliases": ["阿达格拉西布"]},
        "sotorasib": {"name": "sotorasib", "aliases": ["ソトラシブ", "AMG 510"]},
    }
    assert case_reference.find_candidate(cands, ["替雷利珠单抗"]) == "tislelizumab"
    assert case_reference.find_candidate(cands, ["ソトラシブ"]) == "sotorasib"
    assert case_reference.find_candidate(cands, ["未确认的新名称"]) is None
    assert case_reference.find_candidate(cands, ["", "—", "  "]) is None
    assert "" not in case_reference.alias_index(cands)


# ---------------- R02 · причина остановки ----------------


def test_r02_sponsor_decision_has_no_motive():
    st = interpret_stop("Sponsor Decision")
    assert st["primary"] == "sponsor_decision" and not st["explicit_harm"]
    assert interpret_stop("Company Decision")["primary"] == "sponsor_decision"


@pytest.mark.parametrize(
    "why,primary,excluded",
    [
        ("The decision was not based on safety concerns. Business reasons.", "business", "safety"),
        ("Administrative hold pending non-safety related changes", "temporary", "safety"),
        ("Study stopped due to dose-limiting adverse events", "safety", None),
        ("Lack of efficacy", "efficacy", None),
        ("Pending Interim Analysis", "interim", None),
        ("Due to low accrual and futility", "efficacy", None),
        (
            "An interim analysis confirmed the primary PFS endpoint had been reached",
            "positive",
            None,
        ),
        ("FDA Clinical Hold", "safety_unclear", None),
    ],
)
def test_r02_stop_interpretation(why, primary, excluded):
    st = interpret_stop(why)
    assert st["primary"] == primary
    if excluded:
        assert excluded in st["excluded"]


def test_r02_audit_corpus_has_no_contradicted_labels():
    """65 причин остановки выпуска B: там, где текст прямо исключает мотив, мы его не
    присваиваем (на базе было 31 противоречие)."""
    rows = list(csv.DictReader(FIX.open(encoding="utf-8-sig")))
    assert len(rows) == 65
    bad = []
    for r in rows:
        st = interpret_stop(r["why_stopped"])
        if (
            r["review_against_in_record_text"] == "explicit_contradiction"
            and st["primary"] == r["assigned_label"]
        ):
            bad.append(r["ctgov_id"])
    assert bad == []


def test_r02_measure_for_named_component_is_not_transferred():
    raws = [
        study(
            "NCT04952753",
            [drug("NIS793"), drug("tislelizumab")],
            status="TERMINATED",
            why="The study was terminated early due to the halt of NIS793 treatment and "
            "urgent safety measures issued in July and August 2023",
        )
    ]
    evs, cands, _ = _resolve(raws)
    by = {e.id: e for e in evs}
    scores = scoring.score_all(list(cands.values()), by)
    assert scores["NIS793"]["action"] == "снизить приоритет"
    assert scores["tislelizumab"]["priority"] > 0
    assert not scores["tislelizumab"]["stop_factors"]


def test_r02_stop_never_confirms_rights_and_results_do_not_raise_clinical():
    base = study("NCT6", [drug("ZQ-11")], phases=("PHASE2",))
    stopped = study(
        "NCT6",
        [drug("ZQ-11")],
        phases=("PHASE2",),
        status="TERMINATED",
        why="Sponsor Decision",
        results="2026-11-20",
    )
    ev0, c0, _ = _resolve([base])
    evs, c1, _ = _resolve([stopped])
    s0 = next(iter(scoring.score_all(list(c0.values()), {e.id: e for e in ev0}).values()))
    s1 = next(iter(scoring.score_all(list(c1.values()), {e.id: e for e in evs}).values()))
    # остановка права не подтверждает: у отраслевого спонсора остаётся «нужна лицензия» (0,4)
    assert s1["axes"]["rights"]["value"] in (None, 0.4)
    assert s1["axes"]["clinical"]["value"] <= s0["axes"]["clinical"]["value"]
    assert s1["status"] == "Требует проверки"
    assert s1["next_action"] == "Проверить клинический и регуляторный риск."


def test_r02_external_signal_creates_check_and_clinical_readout_lowers_clinical():
    raws = [study("NCT7", [drug("QA102")], phases=("PHASE2",), results="2026-10-01")]
    evs, cands, _ = _resolve(raws)
    ctx = {
        "QA102": {
            "clinical_readout": {"primary_met": False},
            "external_signals": [
                {"summary": "первичная точка не достигнута", "status": "requires_check"}
            ],
        }
    }
    s = scoring.score_all(list(cands.values()), {e.id: e for e in evs}, rf_context=ctx)["QA102"]
    plain = scoring.score_all(list(cands.values()), {e.id: e for e in evs})["QA102"]
    assert s["axes"]["clinical"]["value"] < plain["axes"]["clinical"]["value"]
    assert any(x["kind"] == "check" for x in s["constraints"])
    assert s["action"] != "разработка"


def test_r02_past_primary_completion_means_check_update():
    raws = [study("NCT8", [drug("ZQ-12")], phases=("PHASE2",))]
    raws[0]["record"]["protocolSection"]["statusModule"]["primaryCompletionDateStruct"] = {
        "date": "2026-03-01",
        "type": "ESTIMATED",
    }
    evs, cands, _ = _resolve(raws)
    s = scoring.score_all(list(cands.values()), {e.id: e for e in evs}, as_of="2026-11-28")
    assert "уже прошёл" in next(iter(s.values()))["revision_trigger"]


# ---------------- R03 · экономика ----------------


def test_r03_bms_training_numbers_and_price_change():
    base = pharmacoecon.license_deal(pharmacoecon.license_params("base"))
    low = pharmacoecon.license_deal(pharmacoecon.license_params("base", net_price_rub=70000))
    assert base["launch_year_revenue_mrub"] == pytest.approx(64.125, abs=1e-3)
    assert low["launch_year_revenue_mrub"] == pytest.approx(49.875, abs=1e-3)
    assert base["contribution_after_upfront_mrub"] == pytest.approx(16.956, abs=1e-3)
    assert low["contribution_after_upfront_mrub"] == pytest.approx(-21.354, abs=1e-3)


def test_r03_threshold_1647_negative_1648_positive():
    neg = pharmacoecon.license_deal(pharmacoecon.license_params("base", annual_new_entries=1647))
    pos = pharmacoecon.license_deal(pharmacoecon.license_params("base", annual_new_entries=1648))
    assert neg["contribution_after_upfront_mrub"] < 0 < pos["contribution_after_upfront_mrub"]


def test_r03_zero_uptake_means_zero_volume_not_margin():
    r = pharmacoecon.license_deal(pharmacoecon.license_params("base", uptake_share=0))
    assert r["launch_year_revenue_mrub"] == 0 and r["threshold_flow"] is None
    assert r["threshold_reason"] == "no_volume" and r["margin_per_unit_rub"] > 0


def test_r03_candidate_without_profile_gets_no_bms_money():
    cand = {"id": "QA102", "name": "QA102", "score": {}}
    r = recalc.for_candidate(cand, {}, "base", {})
    assert r["status"] == "insufficient_data" and r["after"] is None and r["deal"] is None
    assert {m["field"] for m in r["missing"]} >= {"annual_new_entries", "net_price_rub"}
    t = recalc.for_candidate(cand, {}, "base", {}, mode="training")
    assert t["status"] == "ready" and t["asset"] == "BMS-986365"
    assert t["label"].startswith("Учебный сценарий лицензии BMS")


def test_r03_preserves_pinned_demand_and_license_inputs():
    cand = {"id": "BMS986365", "name": "BMS-986365", "score": {}}
    demand = {"net_price_per_pack": None, "sources": {"IN11": "Архивный срез"}}
    ctx = {
        "cohort": "Когорта из среза",
        "demand": demand,
        "license": {
            "profile": {"asset": recalc.TRAINING_ASSET, "kind": "training"},
            "net_price_rub": 70_000,
            "sources": "Цена из архивного сценария",
        },
    }
    result = recalc.for_candidate(cand, ctx, mode="training")
    assert result["cohort"] == ctx["cohort"]
    assert result["demand_profile"] == demand
    assert result["deal_sources"] == ctx["license"]["sources"]
    assert result["after"]["deal"]["params"]["net_price_rub"] == 70_000


def test_r03_demand_only_context_carries_no_license_result():
    cand = {"id": "example", "name": "example", "score": {}}
    profile = {"net_price_per_pack": 25_000, "sources": {"IN11": "Допущение"}}
    result = recalc.for_candidate(cand, {"demand": profile})
    assert result["after"] is None
    assert result["demand_profile"] == profile


def test_r03_negative_and_out_of_range_inputs_rejected_with_field():
    r = pharmacoecon.license_deal(
        pharmacoecon.license_params("base", variable_cost_rub=-35000, upfront_mrub=-52)
    )
    assert not r["ok"] and any("variable_cost_rub" in e for e in r["errors"])
    assert any("upfront_mrub" in e for e in r["errors"])
    with pytest.raises(ValueError, match="switch_share"):
        pharmacoecon.budget_impact(1000, 1.5, 300000)
    with pytest.raises(ValueError, match="continuation"):
        pharmacoecon.patient_cycles(100, [1, -0.4])


def _demand(**kw):
    base = dict(
        annual_new_entries=2000,
        access_share=0.5,
        uptake_share=0.15,
        months_on_therapy=6,
        launch_year=2028,
        mg_per_dose=300,
        doses_per_day=2,
        mg_per_unit=100,
        units_per_pack=60,
        conventional_price_per_patient_month=90000,
        horizon_years=3,
    )
    base.update(kw)
    return pharmacoecon.demand(pharmacoecon.DemandInputs(**base))


def test_r03_physical_price_vs_conventional_and_zero_vs_missing():
    phys = _demand(net_price_per_pack=30000)
    assert phys["years"][0]["revenue_rub"] == pytest.approx(68_625_000)
    assert phys["conventional"][0]["revenue_rub"] == pytest.approx(64_125_000)
    assert phys["revenue_basis"] == "physical"
    zero = _demand(net_price_per_pack=0)
    assert zero["years"][0]["revenue_rub"] == 0 and zero["readiness"]["price"]
    missing = _demand(net_price_per_pack=None)
    assert missing["years"][0]["revenue_rub"] is None and "IN11" in missing["missing_revenue"]
    with pytest.raises(ValueError, match="uptake_share"):
        _demand(uptake_share=1.5)


# ---------------- R04 · компараторы ----------------


@pytest.mark.parametrize(
    "cond",
    [
        "Non-metastatic Castration-Resistant Prostate Cancer",
        "nonmetastatic castration resistant prostate cancer",
        "nmCRPC",
    ],
)
def test_r04_nmcrpc_synonyms_same_set_without_vision(cond):
    r = case_reference.comparators_for([cond])
    names = {t["name"] for t in r["comparable"]}
    assert names == {"SPARTAN", "PROSPER", "ARAMIS"}
    assert "VISION" not in {t["name"] for t in r["trials"]}


def test_r04_states_give_different_answers():
    mc = case_reference.comparators_for(["Metastatic Castration-resistant Prostate Cancer"])
    assert mc["status"] == "ok" and not mc["comparable"] and len(mc["indirect"]) == 18
    assert all("линия терапии кандидата не определена" in t["limits"] for t in mc["indirect"])
    loc = case_reference.comparators_for(["Localized Prostate Cancer"])
    assert loc["status"] == "no_match" and loc["trials"] == []
    unk = case_reference.comparators_for(["Prostate Cancer"])
    assert unk["status"] == "state_unknown" and unk["trials"] == [] and unk["ask"]
    mixed = case_reference.comparators_for(["mCRPC", "mHSPC"])
    assert mixed["status"] == "mixed" and not mixed["comparable"]
    assert case_reference.comparators_for(["Dry Age-related Macular Degeneration"]) is None


def test_r04_bms_line_post_arpi_separates_biomarker_and_taxane_trials():
    r = case_reference.comparators_for(
        ["Metastatic Castration-resistant Prostate Cancer"],
        cohort="мКРРПЖ с прогрессированием после одного предшествующего ARPI",
    )
    assert r["line"] == "post_arpi"
    by = {t["name"]: t for t in r["indirect"]}
    assert "биомаркер" in by["PSMAfore"]["limits"] and "таксан" in by["VISION"]["limits"]


# ---------------- R05 · ограничения маршрутов и шкала ----------------


def _qa(ctx):
    raws = [
        study(
            "NCT9",
            [drug("QA102")],
            phases=("PHASE2",),
            results="2026-10-01",
            allocation="RANDOMIZED",
            enrollment=150,
        )
    ]
    evs, cands, _ = _resolve(raws)
    return scoring.score_all(
        list(cands.values()), {e.id: e for e in evs}, rf_context={"QA102": ctx}
    )["QA102"]


def test_r05_no_rights_closes_own_routes_but_allows_license_check():
    s = _qa({"rights_score": 0, "rights_why": "права у MingMed", "team_route": "разработка"})
    assert s["action"] not in ("разработка", "производство")
    assert s["team_route_blocked"]["route"] == "разработка"
    assert any(x["route"] == "разработка" and x["kind"] == "stop" for x in s["constraints"])
    assert any(x["route"] == "лицензирование" and x["kind"] == "check" for x in s["constraints"])


def test_r05_confirmed_block_and_documented_lift():
    blocked = _qa(
        {
            "route_blocks": [
                {
                    "route": "лицензирование",
                    "status": "confirmed",
                    "reason": "правообладатель отказал",
                    "source": "письмо",
                    "date": "2026-11-20",
                    "author": "бизнес",
                }
            ],
            "team_route": "лицензирование",
        }
    )
    assert blocked["action"] != "лицензирование"
    lifted = _qa(
        {
            "route_blocks": [
                {
                    "route": "лицензирование",
                    "status": "lifted",
                    "reason": "отказ отозван",
                    "date": "2026-11-25",
                }
            ],
            "team_route": "лицензирование",
        }
    )
    assert lifted["action"] == "лицензирование"
    assert any(x["kind"] == "lifted" for x in lifted["constraints"])


def test_r05_full_width_intervals_are_not_coverage():
    r = scale.evaluate({d: (0, 4) for d in scale.DOMAINS})
    assert (r.s_min, r.s_max) == (0, 100) and r.coverage_pct == 0 and r.informative_pct == 0
    assert r.admission != "Пройдено"
    exact = scale.evaluate({d: 2 for d in scale.DOMAINS})
    assert exact.informative_pct == 100


def test_r05_team_decision_labelled_and_auto_kept_in_history():
    s = _qa(
        {
            "team_route": "наблюдать",
            "team_reason": "Мы советуем ждать.",
            "team_author": "команда 49А",
            "team_date": "2026-11-29",
        }
    )
    assert s["action"] == "наблюдать" and s["action_source"] == "team"
    assert s["status"] == "Решение команды" and s["decided_at"] == "2026-11-29"
    if s.get("auto_action"):
        assert s["auto_action"] != "наблюдать"


def test_counts_of_constraint_kinds_are_known():
    s = _qa({})
    assert Counter(x["kind"] for x in s["constraints"]) <= Counter(stop=9, check=9, lifted=9)
