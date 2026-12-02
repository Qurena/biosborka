"""Приложение радара (API + веб-интерфейс) на синтетических срезах — без сети и БД."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from copy import deepcopy
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import radar as radar_api
from app.radar import case_reference, snapshot
from app.radar.events import ctgov_events
from app.radar_app import WEB, app
from tests.radar.test_radar_core import drug, study

START, END = date(2026, 11, 1), date(2026, 11, 28)
RF_CTX = {
    "BMS-986365": {
        "cohort": "мКРРПЖ после одного ARPI",
        "modality": "small_molecule",
        "demand": {
            "annual_new_entries": 2000,
            "access_share": 0.5,
            "uptake_share": 0.15,
            "months_on_therapy": 6,
            "launch_year": 2028,
            "conventional_price_per_patient_month": 90000,
        },
        "license": {
            "sources": "учебный сценарий",
            "profile": {
                "asset": "BMS-986365",
                "kind": "training",
                "label": "Учебный сценарий лицензии BMS‑986365",
                "valuation": "2025-06-30",
            },
        },
    },
}
A = "radar_2026-11-01_2026-11-15.json"
B = "radar_2026-11-01_2026-11-28.json"
WATCH = [{"key": "bms-986365", "aliases": ["BMS-986365", "CC-94676", "dezandrodeg"]}]


def _events(extra_ncts=()):
    raws = [
        study(
            "NCT90000001",
            [drug("CC-94676", ["BMS-986365"]), drug("Docetaxel")],
            phases=("PHASE3",),
            conditions=("Metastatic Castration-resistant Prostate Cancer",),
            sponsor="Bristol-Myers Squibb",
        ),
        study("NCT90000002", [drug("ZX-101")], conditions=("Pancreatic Cancer",)),
        study(
            "NCT90000003",
            [drug("ZX-101 tablets", ["zetamivir"])],
            conditions=("Pancreatic Cancer",),
            countries=("Japan",),
        ),
        study(
            "NCT90000004",
            [drug("AB-777")],
            status="TERMINATED",
            why="Sponsor decision (business reasons)",
            conditions=("Obesity",),
            countries=("China",),
        ),
    ]
    raws += [study(n, [drug("QQ-555")], conditions=("Asthma",)) for n in extra_ncts]
    return [e for r in raws for e in ctgov_events(r, START, END)]


@pytest.fixture
def snapdir(tmp_path, monkeypatch):
    d = tmp_path / "snapshots"
    d.mkdir()
    monkeypatch.setattr(snapshot, "DEFAULT_OUT", d)
    monkeypatch.setattr(snapshot, "load_rf_context", lambda: RF_CTX)
    a = snapshot.build_snapshot(
        _events(),
        {"ctgov": {"records": 4}},
        START,
        date(2026, 11, 15),
        "Срез A",
        rf_context=RF_CTX,
        watchlist=WATCH,
    )
    b = snapshot.build_snapshot(
        _events(["NCT90000005"]),
        {"ctgov": {"records": 5}},
        START,
        END,
        "Срез B",
        rf_context=RF_CTX,
        watchlist=WATCH,
    )
    b["changes"] = snapshot.diff(a, b)
    for name, snap in ((A, a), (B, b)):
        (d / name).write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    (d / "notes.json").write_text("{}")  # посторонний файл не должен считаться срезом
    radar_api._load.cache_clear()
    return d


@pytest.fixture
def client(snapdir):
    with TestClient(app) as c:
        yield c


def test_health_and_index(client):
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["snapshots"] == 2
    page = client.get("/")
    assert page.status_code == 200 and "Биосборка" in page.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/api/docs").status_code == 200


def test_list_snapshots_ignores_foreign_files(client):
    ids = [s["id"] for s in client.get("/api/v1/radar/snapshots").json()]
    assert ids == [A, B]


@pytest.mark.parametrize("bad", ["notes.json", "..%2F..%2Fetc.json", "radar_x.json"])
def test_snapshot_name_is_validated(client, bad):
    assert client.get(f"/api/v1/radar/snapshots/{bad}").status_code == 404


def test_release_structure(client):
    r = client.get(f"/api/v1/radar/snapshots/{B}").json()
    assert r["label"] == "Срез B"
    assert r["counts"]["events"] > 0
    assert set(r["events_by_country"]) >= {"US", "JP", "CN"}
    assert r["release"], "выпуск не пуст"
    for c in r["release"]:
        assert {"s_min", "s_max", "action"} <= set(c["queue"])
        assert 0 <= c["queue"]["s_min"] <= c["queue"]["s_max"] <= 100
    assert r["watchlist"]["bms-986365"]["id"]
    # страница выпуска не получает тяжёлые поля, они приходят по full=1
    assert r["changes"] is None and r["ranking"] == []
    full = client.get(f"/api/v1/radar/snapshots/{B}?full=1").json()
    assert full["changes"]["previous_label"] == "Срез A" and full["ranking"]


def test_release_sources_link_to_exact_version_and_source_scope(client, snapdir):
    path = snapdir / B
    s = json.loads(path.read_bytes())
    s["sources"]["openfda"] = {"status": "checked", "events": 0}
    s["sources"]["manual"] = {"status": "has_events", "events": 1}
    e = next(iter(s["events"].values())).copy()
    e.update(
        {
            "id": "manual:pmda-example",
            "type": "approval",
            "countries": ["JP"],
            "source": {**e["source"], "name": "manual:PMDA"},
            "details": {"authority": "PMDA", "decision_country": "JP"},
        }
    )
    s["events"][e["id"]] = e
    path.write_bytes(json.dumps(s, ensure_ascii=False).encode())

    url = f"/api/v1/radar/snapshots/{B}"
    release = client.get(url).json()
    assert release["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    rows = {(x["country"], x["source"]): x for x in release["coverage"]}
    assert rows[("US", "openFDA / Drugs@FDA")]["events"] == 0
    assert rows[("JP", "jRCT / JPRN")]["status"] == "not_checked"
    assert rows[("CN", "NMPA")]["events"] is None
    assert rows[("JP", "PMDA / MHLW")]["status"] == "has_events"
    assert release["decisions_by_jurisdiction"] == {"PMDA (JP)": 1}
    for row in release["coverage"]:
        items = client.get(f"{url}/events", params=row["filter"]).json()["items"]
        assert len(items) == (row["events"] or 0)
    assert client.get(f"{url}/events", params={"scope": "trial"}).json()["total"] == (
        len(s["events"]) - 1
    )


def test_candidate_decisive_source_preserves_registry_update_and_expected_dates():
    url = "/api/v1/radar/snapshots/radar_2026-10-01_2026-11-28_r2.json"
    with TestClient(app) as client:
        release = client.get(url).json()
        afimetoran = next(x["event"] for x in release["release"] if x["id"] == "afimetoran")
        assert afimetoran["type"] == "enrollment_started"
        assert afimetoran["expected"]["primary_completion"] == "2030-04"
        assert afimetoran["date"] != afimetoran["published_at"]
        pociredir = client.get(f"{url}/candidates", params={"q": "pociredir"}).json()["items"][0]
        assert pociredir["event"]["record_id"] == "NCT07401823"
        assert pociredir["event"]["date_basis"] == "last_update"
        assert pociredir["event"]["quote"] == "Sponsor Decision"
        assert pociredir["event"]["program_signals"][0]["url"].startswith("https://www.sec.gov/")


def test_cross_country_merge_into_one_candidate(client):
    items = client.get(f"/api/v1/radar/snapshots/{B}/candidates", params={"q": "zx"}).json()
    zx = [c for c in items["items"] if "ZX-101" in c["aliases"]]
    assert len(zx) == 1 and set(zx[0]["countries"]) == {"US", "CN", "JP"}


def test_candidates_filters(client):
    all_ = client.get(f"/api/v1/radar/snapshots/{B}/candidates").json()
    us = client.get(f"/api/v1/radar/snapshots/{B}/candidates", params={"country": "JP"}).json()
    assert 0 < us["total"] <= all_["total"]
    lic = client.get(
        f"/api/v1/radar/snapshots/{B}/candidates", params={"action": "лицензирование"}
    ).json()
    assert all(c["action"] == "лицензирование" for c in lic["items"])
    page = client.get(f"/api/v1/radar/snapshots/{B}/candidates", params={"limit": 1}).json()
    assert len(page["items"]) == 1


def test_events_filters_and_three_dates(client):
    ev = client.get(f"/api/v1/radar/snapshots/{B}/events", params={"type": "trial_stopped"}).json()
    assert ev["total"] >= 1
    e = ev["items"][0]
    assert e["event_date"] and e["source"]["published_at"] and e["source"]["fetched_at"]
    assert e["stop_reason"] == "business"
    cn = client.get(f"/api/v1/radar/snapshots/{B}/events", params={"country": "CN"}).json()
    assert all("CN" in x["countries"] for x in cn["items"])
    none = client.get(
        f"/api/v1/radar/snapshots/{B}/events", params={"date_from": "2030-01-01"}
    ).json()
    assert none["total"] == 0


def test_event_candidate_ids_point_to_real_candidates(client):
    s = json.loads((snapshot.DEFAULT_OUT / B).read_text(encoding="utf-8"))
    for e in s["events"].values():
        assert set(e["candidate_ids"]) <= set(s["candidates"])


def test_bms_dossier_has_team_context_demand_and_comparators(client):
    rel = client.get(f"/api/v1/radar/snapshots/{B}").json()
    cid = rel["watchlist"]["bms-986365"]["id"]
    d = client.get(f"/api/v1/radar/snapshots/{B}/candidates/{cid}/dossier").json()
    assert d["candidate"]["modality"] == "small_molecule"  # ручное уточнение модальности
    assert d["sections"]["cohort"] == "мКРРПЖ после одного ARPI"
    dm = d["sections"]["rf_demand_monthly"]
    assert dm["years"][0]["patient_months"] == pytest.approx(712.5)
    assert dm["conventional"][0]["revenue_rub"] == pytest.approx(64_125_000)
    comp = d["sections"]["comparators"]
    assert comp and "mCRPC" in comp["states"]
    assert all("mcrpc" in t["disease_state"].lower() for t in comp["trials"])
    assert d["team_dossier"] and len(d["team_dossier"]["steps"]) == 14
    assert d["scale"]["contributions"]["clinical"]["lo"] == 1  # клиника 1–2 из досье команды
    md = client.get(
        f"/api/v1/radar/snapshots/{B}/candidates/{cid}/dossier", params={"format": "md"}
    ).json()["markdown"]
    assert "Разбор аналитиков" in md and "С кем сравниваем" in md


def test_dossier_without_context_lists_gaps(client):
    items = client.get(f"/api/v1/radar/snapshots/{B}/candidates", params={"q": "AB-777"}).json()
    cid = items["items"][0]["id"]
    d = client.get(f"/api/v1/radar/snapshots/{B}/candidates/{cid}/dossier").json()
    gaps = " ".join(d["gaps"])
    assert "ГРЛС" in gaps and "патент" in gaps.lower()
    assert d["sections"]["comparators"] is None  # не РПЖ — опорные КИ РПЖ не подмешиваются


def test_dossier_unknown_candidate_404(client):
    assert client.get(f"/api/v1/radar/snapshots/{B}/candidates/nope/dossier").status_code == 404


def test_diff_endpoint(client):
    d = client.get(f"/api/v1/radar/snapshots/{B}/diff/{A}").json()
    assert d["previous_label"] == "Срез A"
    assert any(c["priority_before"] is None for c in d["candidates"])  # QQ-555 новый


def test_full_diff_preserves_exact_pair_and_selected_candidate(client):
    path = f"/api/v1/radar/snapshots/{B}/diff/{A}"
    d = client.get(path, params={"full": True, "q": "qq-555"}).json()
    assert d["before"]["id"] == A and d["after"]["id"] == B
    assert d["total"] == 1
    row = d["candidates"][0]
    assert row["kind"] == "added" and row["before"] is None
    assert row["events"][0]["after"]["record_id"] == "NCT90000005"
    selected = client.get(
        path, params={"full": True, "candidate": row["candidate"], "q": "other"}
    ).json()
    assert selected["total"] == 0 and selected["selected"] == row

    reverse = client.get(
        f"/api/v1/radar/snapshots/{A}/diff/{B}", params={"full": True, "q": "QQ-555"}
    ).json()["candidates"][0]
    assert reverse["kind"] == "removed"
    assert reverse["before"] == row["after"] and reverse["after"] is None
    assert reverse["events"][0]["before"] == row["events"][0]["after"]
    assert client.get(f"/api/v1/radar/snapshots/{A}/diff/{A}?full=true").json()["total"] == 0


def test_stored_ab_comparison_attributes_yj001_change_to_sample():
    base = snapshot.DEFAULT_OUT
    before = json.loads((base / "radar_2026-10-01_2026-10-31_r2.json").read_text(encoding="utf-8"))
    after = json.loads((base / "radar_2026-10-01_2026-11-28_r2.json").read_text(encoding="utf-8"))
    row = next(c for c in snapshot.compare_versions(before, after) if c["candidate"] == "YJ001")
    assert row["before"]["priority"] == 52.9 and row["after"]["priority"] == 37.4
    assert row["events"] == []
    (factor,) = row["factors"]
    assert factor["kind"] == "sample" and factor["axis"] == "competition"
    assert factor["comparison_counts"] == [1, 16]
    assert factor["before"]["value"] == 0.833 and factor["after"]["value"] == 0.238


def test_comparison_distinguishes_source_update_from_refetch(snapdir):
    before = json.loads((snapdir / B).read_text(encoding="utf-8"))
    after = deepcopy(before)
    cid = next(c["id"] for c in before["candidates"].values() if c["name"] == "QQ-555")
    eid = before["candidates"][cid]["event_ids"][0]
    after["events"][eid]["source"]["fetched_at"] = "2026-11-30T12:04:05+00:00"
    assert snapshot.compare_versions(before, after) == []

    after["events"][eid]["source"]["published_at"] = "2026-11-29"
    (row,) = snapshot.compare_versions(before, after)
    assert row["kind"] == "events" and not row["factors"]
    assert row["events"][0]["after"]["published_at"] == "2026-11-29"


def test_case_reference_and_team_endpoints(client):
    ref = client.get("/api/v1/radar/case/reference").json()
    assert len(ref["trials"]) == 35 and ref["trials"][0]["id"] == "KI-01"
    assert any(x["value"] == 59405 for x in ref["rf_2024"])
    team = client.get("/api/v1/radar/team").json()
    assert len(team["acceptance"]) == 17
    assert [r["code"] for r in team["demand_inputs_bms"]][:3] == ["IN01", "IN02", "IN03"]


def test_methodology(client):
    m = client.get("/api/v1/radar/methodology").json()
    assert sum(m["weights"].values()) == 100 and m["thresholds"] == [40, 65]


def test_scale_endpoint_and_validation(client):
    r = client.post("/api/v1/radar/scale", json={"scores": {"clinical": {"lo": 1, "hi": 2}}})
    assert r.json()["s_min"] == 5 and r.json()["s_max"] == 90
    bad = client.post("/api/v1/radar/scale", json={"scores": {}, "weights": {"clinical": 50}})
    assert bad.status_code == 422


def test_demand_endpoint(client):
    r = client.post(
        "/api/v1/radar/demand",
        json={
            "inputs": {
                "annual_new_entries": 2000,
                "access_share": 0.5,
                "uptake_share": 0.15,
                "months_on_therapy": 6,
                "launch_year": 2028,
                "launch_month": 7,
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["years"][0]["patient_months"] == pytest.approx(262.5)
    assert (
        client.post(
            "/api/v1/radar/demand",
            json={
                "inputs": {
                    "annual_new_entries": 1,
                    "access_share": 1,
                    "uptake_share": 1,
                    "months_on_therapy": 1,
                    "launch_year": 2028,
                    "launch_month": 14,
                }
            },
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    "kind,args,check",
    [
        (
            "funnel",
            {"base": 10000, "steps": [{"label": "a", "share": 0.7}, {"label": "b", "share": 0.12}]},
            lambda r: r[-1]["n"] == pytest.approx(840),
        ),
        (
            "icer",
            {"cost_new": 1_800_000, "effect_new": 2.5, "cost_ref": 1_200_000, "effect_ref": 2.0},
            lambda r: r["icer"] == pytest.approx(1_200_000),
        ),
        (
            "qaly",
            {"pf_years": 1.5, "pp_years": 1, "u_pf": 0.8, "u_pp": 0.6},
            lambda r: r["qaly"] == pytest.approx(1.8),
        ),
        (
            "cycles",
            {"starts": 100, "continuation": [1, 0.8, 0.6]},
            lambda r: r["patient_cycles"] == pytest.approx(240),
        ),
        (
            "budget",
            {"eligible": 1000, "switch_share": 0.2, "extra_cost_per_patient": 300000},
            lambda r: r["extra_budget_rub"] == 60_000_000,
        ),
        (
            "cagr",
            {"n_start": 100, "n_end": 121, "years": 2},
            lambda r: r["cagr"] == pytest.approx(0.1),
        ),
    ],
)
def test_pharmacoecon_endpoint(client, kind, args, check):
    r = client.post("/api/v1/radar/pharmacoecon", json={"kind": kind, "args": args})
    assert r.status_code == 200 and check(r.json())


def test_pharmacoecon_errors(client):
    assert (
        client.post("/api/v1/radar/pharmacoecon", json={"kind": "nope", "args": {}}).status_code
        == 404
    )
    assert (
        client.post("/api/v1/radar/pharmacoecon", json={"kind": "icer", "args": {}}).status_code
        == 422
    )


def test_deal_endpoint_reproduces_team_model(client):
    r = client.post("/api/v1/radar/deal", json={"scenario": "base"}).json()
    assert r["contribution_after_upfront_mrub"] == pytest.approx(16.956, abs=1e-3)
    assert client.post("/api/v1/radar/deal", json={"scenario": "zzz"}).status_code == 422


def test_recalc_price_change_flips_conclusion(client):
    rel = client.get(f"/api/v1/radar/snapshots/{B}").json()
    cid = rel["watchlist"]["bms-986365"]["id"]
    r = client.post(
        f"/api/v1/radar/snapshots/{B}/candidates/{cid}/recalc",
        json={"overrides": {"net_price_rub": 70000}},
    ).json()
    assert r["before"]["deal"]["next_step"] == "Запросить права и условия"
    assert r["after"]["deal"]["next_step"] == "Пересмотреть условия"
    assert r["parameter_basis"] == "snapshot"
    assert any("Знак вклада изменился" in line for line in r["explanation"])
    assert r["after"]["scale"]["contributions"]["economics"]["lo"] == 0  # вклад < 0 → 0 баллов
    assert r["before"]["scale"]["contributions"]["economics"]["lo"] > 0
    metrics = {c["metric"] for c in r["changes"]}
    assert {"Вклад после аванса", "Порог годового потока"} <= metrics


def test_legacy_recalc_labels_current_reference(client, snapdir):
    path = snapdir / B
    s = json.loads(path.read_text(encoding="utf-8"))
    del s["rf_context"]
    path.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    cid = s["watchlist"]["bms-986365"]
    response = client.post(f"/api/v1/radar/snapshots/{B}/candidates/{cid}/recalc", json={})
    assert response.status_code == 200
    result = response.json()
    assert result["parameter_basis"] == "current_reference"
    assert result["status"] == "ready"


@pytest.mark.parametrize(
    "override,field", [({"uptake_share": 0.25}, "uptake"), ({"launch_year": 2030}, "launch")]
)
def test_recalc_uptake_and_launch_year(client, override, field):
    rel = client.get(f"/api/v1/radar/snapshots/{B}").json()
    cid = rel["watchlist"]["bms-986365"]["id"]
    r = client.post(
        f"/api/v1/radar/snapshots/{B}/candidates/{cid}/recalc", json={"overrides": override}
    ).json()
    b = r["before"]["deal"]["contribution_after_upfront_mrub"]
    a = r["after"]["deal"]["contribution_after_upfront_mrub"]
    assert (a > b) if field == "uptake" else (a < b)


def test_recalc_invalid_input_reported(client):
    rel = client.get(f"/api/v1/radar/snapshots/{B}").json()
    cid = rel["watchlist"]["bms-986365"]["id"]
    r = client.post(
        f"/api/v1/radar/snapshots/{B}/candidates/{cid}/recalc",
        json={"overrides": {"access_share": 3}},
    )
    assert r.status_code == 422 and "access_share" in r.text


def test_market_endpoint(client):
    r = client.post(
        "/api/v1/radar/market",
        json={
            "years": 1,
            "params": {
                "cohort": 1000,
                "line_biomarker_share": 1,
                "access_share": 0.6,
                "uptake_share": 0.2,
                "duration_months": 6,
                "packs_per_month": 1,
                "net_price_rub": 40000,
                "launch_year": 2028,
                "ramp": [1.0],
            },
        },
    )
    assert r.json()["scenarios"]["base"]["years"][0]["revenue_rub"] == 28_800_000


def test_run_validation(client):
    assert (
        client.post(
            "/api/v1/radar/runs", json={"date_from": "2026-11-10", "date_to": "2026-11-01"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/radar/runs", json={"date_from": "2024-01-01", "date_to": "2026-11-01"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/radar/runs", json={"date_from": "2026-11-01", "date_to": "2099-01-01"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/radar/runs",
            json={"date_from": "2026-11-01", "date_to": "2026-11-02", "previous": "x.json"},
        ).status_code
        == 404
    )
    assert client.get("/api/v1/radar/runs/nope").status_code == 404


def test_run_job_builds_snapshot(client, monkeypatch):
    def fake_run(start, end, out_dir, cache, max_pages, label, previous, log, **kw):
        log("ctgov: 0 записей")
        path = out_dir / f"radar_{start}_{end}.json"
        shutil.copy(out_dir / B, path)
        return path

    monkeypatch.setattr(snapshot, "run", fake_run)
    radar_api.JOBS.clear()
    job = client.post(
        "/api/v1/radar/runs",
        json={"date_from": "2026-10-01", "date_to": "2026-10-31", "previous": A},
    ).json()
    for _ in range(50):
        j = client.get(f"/api/v1/radar/runs/{job['id']}").json()
        if j["status"] != "running":
            break
        import time

        time.sleep(0.05)
    assert j["status"] == "done" and j["snapshot"] == "radar_2026-10-01_2026-10-31.json"
    assert any("ctgov" in line for line in j["log"])
    assert client.get("/api/v1/radar/runs").json()[0]["id"] == job["id"]


def test_run_job_error_is_reported(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("CT.gov недоступен")

    monkeypatch.setattr(snapshot, "run", boom)
    radar_api.JOBS.clear()
    job = client.post(
        "/api/v1/radar/runs", json={"date_from": "2026-10-01", "date_to": "2026-10-02"}
    ).json()
    import time

    for _ in range(50):
        j = client.get(f"/api/v1/radar/runs/{job['id']}").json()
        if j["status"] != "running":
            break
        time.sleep(0.05)
    assert j["status"] == "error" and "CT.gov недоступен" in j["error"]


# ---------- статический интерфейс ----------


def test_web_assets_reference_existing_api_routes():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    routes = set(app.openapi()["paths"])
    used = set(re.findall(r'api\(\s*[`"](/[a-z\-]+)', js))
    assert used, "интерфейс обращается к API"
    for u in used:
        assert any(p.startswith("/api/v1/radar" + u) for p in routes), u


def test_index_links_all_tabs():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    tabs = re.findall(r'data-tab="([a-z]+)"', html)
    assert len(tabs) == 7
    for t in tabs:
        assert f'name === "{t}"' in js, f"нет обработчика вкладки {t}"


def test_js_escapes_untrusted_strings():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    assert "const esc" in js
    # Заголовки событий и названия из внешних реестров выводятся только через esc()
    assert "${e.title}" not in js and "${c.name}" not in js


@pytest.mark.skipif(shutil.which("node") is None, reason="нет node")
def test_js_syntax_with_node():
    res = subprocess.run(
        ["node", "--check", str(WEB / "static" / "app.js")], capture_output=True, text=True
    )
    assert res.returncode == 0, res.stderr


def test_team_master_and_case_files_consistent():
    tm = case_reference.team_master()
    assert tm["dossiers"]["bms-986365"]["aliases"][0] == "BMS-986365"
    ids = {t["id"] for t in case_reference.case_data()["trials"]}
    assert ids == {f"KI-{i:02d}" for i in range(1, 36)}
    for d in case_reference.case_data()["drugs"]:
        assert set(d["trial_ids"]) <= ids


def test_rf_context_values_have_sources():
    ctx = json.loads(Path(snapshot.RF_CONTEXT).read_text(encoding="utf-8"))
    bms = ctx["BMS-986365"]
    assert set(bms["demand"]["sources"]) >= {f"IN{i:02d}" for i in range(1, 12)}
    assert bms["demand"]["net_price_per_pack"] is None  # цены упаковки нет — не придумываем
    assert bms["modality_source"]


def test_watchlist_history_alone_does_not_enter_release():
    old = study(
        "NCT90000009",
        [drug("CC-94676", ["BMS-986365"])],
        first_post="2021-01-10",
        start=("2021-02-01", "ACTUAL"),
        last_update="2025-01-01",
        conditions=("Prostate Cancer",),
    )
    old["record"]["protocolSection"]["statusModule"]["studyFirstSubmitDate"] = "2021-01-05"
    fresh = study("NCT90000010", [drug("NEW-123")], conditions=("Asthma",))
    evs = ctgov_events(old, date(1990, 1, 1), END) + ctgov_events(fresh, START, END)
    s = snapshot.build_snapshot(evs, {}, START, END, rf_context={}, watchlist=WATCH)
    assert s["watchlist"]["bms-986365"] in s["candidates"]
    assert s["watchlist"]["bms-986365"] not in s["release"]
    assert any("NEW" in cid.upper() for cid in s["release"])


# ---------- движение и палитра (правила из скиллов анимации) ----------

CSS = (WEB / "static" / "app.css").read_text(encoding="utf-8")
JS = (WEB / "static" / "app.js").read_text(encoding="utf-8")


def test_motion_respects_reduced_motion():
    assert "@media (prefers-reduced-motion: reduce)" in CSS
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in JS
    assert "canAnimate()" in JS


def test_motion_uses_transform_opacity_and_one_curve():
    assert "transition-all" not in CSS and "transition: all" not in CSS
    assert "cubic-bezier(0.23, 1, 0.32, 1)" in CSS and "cubic-bezier(0.23, 1, 0.32, 1)" in JS
    # анимируемые свойства в JS — только opacity и transform
    for frame in re.findall(r"animate\(\[(.*?)\]", JS, flags=re.S):
        props = set(re.findall(r"(\w+):", frame))
        assert props <= {"opacity", "transform"}, props


def test_hover_and_press_are_subtle():
    assert "scale(.97)" in CSS  # нажатие
    assert re.search(r"hover:\s*hover", CSS)  # ховер только на устройствах с мышью
    assert not re.search(r"scale\(1\.0[5-9]|scale\(1\.[1-9]", CSS)  # без «воздушного шара»


def test_palette_is_defined_once_and_routes_share_it():
    for var in ("--dev", "--lic", "--mfg", "--watch", "--down", "--teal", "--navy"):
        assert re.search(rf"{var}:\s*#[0-9a-f]{{6}}", CSS), var
    for route in ("разработка", "лицензирование", "производство", "наблюдать"):
        assert f".b-{route}" in CSS and f'data-route="{route}"' in CSS
    # вне :root нет «сырых» цветов маршрутов — только переменные
    body = CSS.split("}", 1)[1]
    for hexv in ("#0e8c7c", "#3a6fd8", "#7a5bd0", "#c08a1e", "#c4505a"):
        assert hexv not in body, hexv


def test_no_external_scripts_or_fonts():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert not re.search(r'<script[^>]+src="https?://', html)
    links = [u for u in re.findall(r'(?:src|href)="([^"]*)"', html) if not u.startswith("data:")]
    assert all(not u.startswith(("http:", "https:", "//")) for u in links), links


# ---------- минимальный интерфейс (UX): мало текста, всё кликабельно ----------


def test_tabs_are_short():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    labels = re.findall(r'data-tab="[a-z]+">([^<]+)</a>', html)
    assert len(labels) == 7 and all(len(lb) <= 12 for lb in labels), labels


def test_secondary_release_details_use_native_disclosures():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    assert '<details class="fold"' in js  # подробности по запросу
    assert '<details id="release-coverage"' in js
    assert '<details class="source-disclosure">' in js
    assert 'class="lead"' not in js  # нет абзацев-вступлений


def test_candidate_navigation_and_comparison_have_native_controls():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    assert '<a class="btn-link primary" href=' in js
    assert '<details class="li change" name="snapshot-comparison"' in js


def test_case_step_03_has_sliders_with_debounced_recalc():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    for field in ("net_price_rub", "uptake_share", "launch_year"):
        assert f'["{field}"' in js
    assert 'type="range"' in js and "debounce(run)" in js


def test_diff_lists_only_novel_molecules_sorted():
    def cand(cid, prio, action, novel=True, known=False):
        return {
            "name": cid,
            "event_ids": [],
            "novel": novel,
            "known_approved_us": known,
            "score": {"priority": prio, "action": action},
        }

    prev = {"label": "A", "release": [], "candidates": {"X1": cand("X1", 50, "наблюдать")}}
    cur = {
        "label": "B",
        "release": [],
        "events": {},
        "candidates": {
            "X1": cand("X1", 52, "лицензирование"),
            "N9": cand("N9", 70, "разработка"),
            "N2": cand("N2", 40, "наблюдать"),
            "bsa": cand("bsa", 99, "наблюдать", novel=False),
            "old": cand("old", 99, "производство", known=True),
        },
    }
    d = snapshot.diff(prev, cur)
    ids = [c["candidate"] for c in d["candidates"]]
    assert ids == ["X1", "N9", "N2"]  # смена маршрута первой; дженерики и одобренные исключены


# ---------- кэш, расчёт без кнопок, тур ----------


def test_assets_are_versioned_and_cache_headers_set(client):
    page = client.get("/")
    m = re.search(r"/static/app\.js\?v=([0-9a-f]{10})", page.text)
    assert m and f"/static/app.css?v={m.group(1)}" in page.text
    assert page.headers["cache-control"] == "no-cache"
    assert "immutable" in client.get(f"/static/app.js?v={m.group(1)}").headers["cache-control"]
    assert client.get("/static/quality.json").headers["cache-control"] == "no-cache"
    assert client.get("/health").json()["assets"] == m.group(1)


def test_calc_has_no_manual_recalc_buttons():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    assert "Пересчитать" not in js  # всё пересчитывается само
    assert js.count("debounce(") >= 3  # сделка, спрос, ФЭ


def test_scale_uses_clickable_scores():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    # оценки двигаются ползунком 0–4, «нет данных» снимает оценку; режима коридора больше нет
    assert (
        'type="range" min="0" max="4" step="1"' in js and "нет данных" in js and "Коридор" not in js
    )


def _tours_block(js):
    return js[js.index("const TOURS = {") : js.index("const tour = {")]


def test_each_section_has_its_own_instruction():
    """У каждого раздела своя инструкция; селекторы шагов существуют в разметке."""
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    block = _tours_block(js)
    sections = re.findall(r"^  (\w+): \[", block, flags=re.M)
    tabs = {h.split("/")[1] for h in re.findall(r'href="(#/[a-z]+)" data-tab', html)}
    assert tabs <= set(sections) and "dossier" in sections
    for name in sections:
        part = block[block.index(f"  {name}: [") :]
        part = part[: part.index("\n  ],")]
        assert len(re.findall(r"title: ", part)) >= 4, name
    sels = re.findall(r'sel: "([^"]+)"', block)
    markup = js + html
    for sel in sels:
        for token in sel.split():
            for piece in re.findall(r"[#.][\w-]+", token):
                if piece.startswith("#"):
                    assert f'id="{piece[1:]}"' in markup, sel
                else:
                    rx = rf'class(Name)?[=:] ?"[^"]*\b{re.escape(piece[1:])}\b'
                    assert re.search(rx, markup), sel


def test_instruction_autostarts_once_per_device_and_sits_next_to_title():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    # отметка привязана к версии сайта и ставится в момент показа
    assert "howto:${ASSET_V}:${name}" in js and "localStorage.setItem(howtoKey(name)" in js
    assert 'h1.insertAdjacentElement("afterend"' in js and "Как пользоваться" in js
    assert 'id="tour-btn"' not in html  # не в верхней плашке
    assert "HINT_TAIL" in js and "инструкцию ещё раз" in js and "Escape" in js


# ---------- стиль текстов: от лица команды, без тире и противительных союзов ----------
ADVERSATIVE = re.compile(r" — | – |\bно\b|\bоднако\b|\bзато\b|\bхотя\b|(?<![\w-])а(?![\w-])")


def _user_texts(js):
    tour = js[js.index("const TOURS = {") : js.index("const tour = {")]
    texts = re.findall(r'(?:text|title): "([^"]+)"', tour)
    texts += re.findall(r'hint\("([^"]+)"\)', js)
    return texts


def test_tour_and_hints_are_plain_we_voice():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    texts = _user_texts(js)
    assert {"Как собраны данные", "Кандидаты выпуска", "Что изменилось"} <= set(texts)
    bad = [t for t in texts if ADVERSATIVE.search(t)]
    assert not bad, bad
    assert any(t.startswith("Мы ") for t in texts)


def test_backend_recommendations_are_plain():
    real = Path(__file__).resolve().parents[2] / "snapshots" / "radar_2026-10-01_2026-11-28.json"
    s = json.loads(real.read_text(encoding="utf-8"))
    for c in s["candidates"].values():
        sc = c["score"]
        for t in (sc["main_reason"], sc["main_risk"], sc["revision_trigger"]):
            assert "rf_need" not in t and " — " not in t, t


def test_routes_shown_as_nouns():
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    assert '"наблюдать": "ждать данных"' in js and "routeName(a)" in js and "ROUTE_TIP" in js


def test_blacklist_check_has_no_errors_on_site():
    """Сайт проходит проверку docs/blacklist-dev/check.py без ошибок уровня E."""
    root = Path(__file__).resolve().parents[2]
    r = subprocess.run(
        [sys.executable, str(root / "docs/blacklist-dev/check.py"), str(root / "app/web")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert r.returncode == 0, r.stdout


def test_interface_has_no_jury_sections():
    """Интерфейс для пользователей компании: без методологии, автотестов и требований кейса."""
    js = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'data-tab="method"' not in html and "/api/docs" not in html
    for word in ("viewMethod", "автотест", "Требования и проверка", "quality.json"):
        assert word not in js, word
