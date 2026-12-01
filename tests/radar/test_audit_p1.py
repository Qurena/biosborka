"""P1 по аудиту: режим «что было известно на дату», точность дат, черновики ручных событий,
версии без перезаписи, журнал запусков и приём замечаний."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app.api import radar as radar_api
from app.radar import snapshot
from app.radar.events import ctgov_events, known_on, manual_events
from app.radar.sources import http, rospatent
from app.radar_app import app
from tests.radar.test_radar_core import drug, study

START, END = date(2026, 11, 1), date(2026, 11, 28)


def test_event_published_after_cutoff_is_not_known():
    row = {
        "id": "m1",
        "type": "approval",
        "title": "t",
        "url": "https://x",
        "event_date": "2026-11-05",
        "published_at": "2026-12-15",
        "interventions": ["ZX-9"],
        "evidence_quote": "q",
        "checked_by": "Андрей",
    }
    ev = manual_events([row], START, END, "2026-12-16")[0]
    assert not known_on(ev, END)
    row2 = dict(row, published_at="2026-11-06")
    assert known_on(manual_events([row2], START, END, "now")[0], END)


def test_month_only_date_keeps_precision_and_counts_after_month_end():
    raw = study("NCT11", [drug("ZQ-1")], start=("2026-11", "ACTUAL"))
    ev = next(e for e in ctgov_events(raw, START, END) if e.type == "enrollment_started")
    assert ev.details["date_precision"] == "month" and ev.event_date == "2026-11"
    ev.source.published_at = None
    assert not known_on(ev, date(2026, 11, 28)) and known_on(ev, date(2026, 12, 1))


def test_manual_without_quote_is_draft_not_fact():
    row = {
        "id": "m2",
        "type": "approval",
        "title": "t",
        "url": "https://x",
        "event_date": "2026-11-05",
        "interventions": ["ZX-9"],
    }
    assert manual_events([row], START, END, "now") == []


def test_as_known_snapshot_drops_late_events_and_signals():
    evs = [
        e for e in ctgov_events(study("NCT12", [drug("QA-77")], results="2026-11-20"), START, END)
    ]
    late = manual_events(
        [
            {
                "id": "m3",
                "type": "approval",
                "title": "t",
                "url": "https://x",
                "event_date": "2026-11-05",
                "published_at": "2026-12-15",
                "interventions": ["QA-77"],
                "evidence_quote": "q",
                "checked_by": "a",
            }
        ],
        START,
        END,
        "now",
    )
    ctx = {
        "QA-77": {
            "external_signals": [
                {"summary": "позже", "date": "2026-12-10", "kind": "efficacy_readout"}
            ]
        }
    }
    snap = snapshot.build_snapshot(
        evs + late, {}, START, END, rf_context=ctx, watchlist=[], as_known=True
    )
    assert snap["mode"]["kind"] == "as_known" and snap["mode"]["dropped_events"] == 1
    assert "manual:m3" not in snap["events"]
    pinned = next(iter(snap["rf_context"].values()), {})
    assert not pinned.get("external_signals")
    retro = snapshot.build_snapshot(evs + late, {}, START, END, rf_context=ctx, watchlist=[])
    assert "manual:m3" in retro["events"] and retro["mode"]["kind"] == "retrospective"


def test_next_version_never_overwrites(tmp_path):
    p = snapshot.snapshot_path(tmp_path, START, END)
    p.write_text("{}")
    assert snapshot.next_version(tmp_path, START, END) == "r2"
    snapshot.snapshot_path(tmp_path, START, END, "r2").write_text("{}")
    assert snapshot.next_version(tmp_path, START, END) == "r3"


def test_explicit_version_collision_stops_before_reading_sources(tmp_path, monkeypatch):
    path = snapshot.snapshot_path(tmp_path, START, END, "r2")
    path.write_text('{"original": true}', encoding="utf-8")

    def unexpected_collect(*args, **kwargs):
        pytest.fail("Проверка версии должна предшествовать сбору данных")

    monkeypatch.setattr(snapshot, "collect_events", unexpected_collect)
    with pytest.raises(FileExistsError):
        snapshot.run(START, END, out_dir=tmp_path, version="r2")
    assert path.read_text(encoding="utf-8") == '{"original": true}'


def test_concurrent_publication_assigns_two_distinct_versions(tmp_path, monkeypatch):
    write = snapshot.write_atomic
    ready = Barrier(2)

    def sync_write(path, payload):
        if payload["version"] == "r1":
            ready.wait(timeout=5)
        write(path, payload)

    def publish(label):
        return snapshot.publish_snapshot(
            {"label": label, "period": {"from": START.isoformat(), "to": END.isoformat()}}, tmp_path
        )

    monkeypatch.setattr(snapshot, "write_atomic", sync_write)
    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(publish, ("Первый", "Второй")))
    results = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    assert {result["version"] for result in results} == {"r1", "r2"}
    assert {result["label"] for result in results} == {"Первый", "Второй"}
    assert {result["id"] for result in results} == {path.name for path in paths}


def test_patent_enrichment_writes_revision_without_modifying_archive(tmp_path, monkeypatch):
    from scripts import add_rospatent

    events = ctgov_events(
        study("NCT77777", [drug("QA-77")], start=("2026-11-02", "ACTUAL")), START, END
    )
    old = snapshot.build_snapshot(events, {}, START, END, "Архив · r2", watchlist=[])
    old_path = snapshot.publish_snapshot(old, tmp_path, "r2")
    old_bytes = old_path.read_bytes()
    monkeypatch.setattr(add_rospatent.rospatent, "api_key", lambda: "test")
    monkeypatch.setattr(
        add_rospatent.rospatent, "search", lambda *args: {"n_ru_ea": 0, "n_granted": 0}
    )
    monkeypatch.setattr(sys, "argv", ["add_rospatent.py", str(old_path)])

    assert add_rospatent.main() == 0
    assert old_path.read_bytes() == old_bytes
    revised_path = snapshot.snapshot_path(tmp_path, START, END, "r3")
    revised = json.loads(revised_path.read_text(encoding="utf-8"))
    assert revised["id"] == revised_path.name and revised["label"] == "Архив · r3"
    assert revised["derived_from"] == old_path.name
    assert revised["events"] == old["events"]
    assert revised["sources"]["enrichment"]["rospatent"]["checked"] == 1


def test_snapshot_replay_uses_no_network_for_results_or_enrichment(tmp_path, monkeypatch):
    events = ctgov_events(study("NCT77777", [drug("QA-77")], results="2026-11-20"), START, END)
    network_calls = []

    def attempted_network(*args, **kwargs):
        network_calls.append(args[0])
        raise AssertionError("Режим повтора не должен запускать сетевую загрузку")

    def collect(*args):
        assert http.is_cache_only()
        return events, {}

    monkeypatch.setattr(snapshot, "collect_events", collect)
    monkeypatch.setattr(snapshot, "ENRICH_CACHE", tmp_path / "enrichment")
    monkeypatch.setitem(http.fetch.__kwdefaults__, "opener", attempted_network)
    monkeypatch.setattr(rospatent, "api_key", lambda: "test")
    monkeypatch.setattr(rospatent, "_post", attempted_network)
    path = snapshot.run(
        START,
        END,
        out_dir=tmp_path / "snapshots",
        cache=tmp_path / "cache",
        offline=True,
        enrich_top=1,
    )
    snap = json.loads(path.read_text(encoding="utf-8"))

    assert network_calls == [] and not http.is_cache_only()
    assert snap["sources"]["results"] == {
        "read": 0,
        "failed": 1,
        "status": "not_checked",
        "partial": True,
    }
    assert snap["sources"]["enrichment"]["partial"]
    assert snap["enrichment"]["QA77"]["rospatent"] is None


def test_interrupted_job_is_marked_and_feedback_is_idempotent(tmp_path, monkeypatch):
    d = tmp_path / "snapshots"
    d.mkdir()
    monkeypatch.setattr(snapshot, "DEFAULT_OUT", d)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "runs.json").write_text(
        json.dumps(
            [
                {
                    "id": "abc",
                    "status": "running",
                    "log": [],
                    "request": {},
                    "started_at": "2026-11-30T10:00:00",
                }
            ]
        )
    )
    radar_api.JOBS.clear()
    with TestClient(app) as c:
        j = c.get("/api/v1/radar/runs/abc").json()
        assert j["status"] == "interrupted"
        body = {
            "client_id": "client-0001",
            "snapshot": "radar_2026-10-01_2026-11-28_r2.json",
            "candidate": "QA102",
            "section": "Решение",
            "kind": "interpretation",
            "comment": "Первичная точка не достигнута",
        }
        r1 = c.post("/api/v1/radar/feedback", json=body).json()
        r2 = c.post("/api/v1/radar/feedback", json=body).json()
        assert r1["id"] == r2["id"] and r2["duplicate"] is True
        bad = c.post("/api/v1/radar/feedback", json={**body, "kind": "zzz"})
        assert bad.status_code == 422
        run = c.post(
            "/api/v1/radar/runs",
            json={"date_from": "2026-10-01", "date_to": "2026-10-01", "mode": "zzz"},
        )
        assert run.status_code == 422
    radar_api.JOBS.clear()
