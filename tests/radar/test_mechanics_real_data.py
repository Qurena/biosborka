"""Проверка механик на настоящих срезах из репозитория.

Срезы пересчитываются текущим методом во временной папке, после чего проверяются
воспроизводимость, независимость от порядка событий, режим «на дату», согласованность
выпуска и приоритета, сравнение версий и все маршруты API на каждом кандидате.
"""

from __future__ import annotations

import json
import random
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import radar as radar_api
from app.radar import entities, snapshot
from app.radar.events import known_on
from app.radar_app import app

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from rebuild_snapshots import rescore  # noqa: E402

SRC = ROOT / "snapshots"
B = "radar_2026-10-01_2026-11-28_r2.json"
A = "radar_2026-10-01_2026-10-31_r2.json"
VOLATILE = {"run_at", "started", "sha256", "derived_from", "fetched_at", "generated_at"}

pytestmark = pytest.mark.skipif(not (SRC / B).exists(), reason="нет реальных срезов")


def _strip(obj):
    if isinstance(obj, dict):
        return {k: _strip(v) for k, v in obj.items() if k not in VOLATILE}
    if isinstance(obj, list):
        return [_strip(x) for x in obj]
    return obj


@pytest.fixture(scope="module")
def rescored(tmp_path_factory):
    out = {}
    for name in (A, B):
        d = tmp_path_factory.mktemp("snap")
        shutil.copy(SRC / name, d / name)
        out[name] = json.loads(rescore(d / name, None).read_text(encoding="utf-8"))
    return out


def test_rescore_is_reproducible(tmp_path, rescored):
    shutil.copy(SRC / B, tmp_path / B)
    again = json.loads(rescore(tmp_path / B, None).read_text(encoding="utf-8"))
    first = rescored[B]
    assert again["release"] == first["release"]
    assert _strip(again["candidates"]) == _strip(first["candidates"])
    assert again["counts"] == first["counts"]


def test_entity_resolution_ignores_event_order():
    snap = json.loads((SRC / B).read_text(encoding="utf-8"))
    events = [snapshot.event_from_dict(e) for e in snap["events"].values()]
    base, _ = entities.resolve(events)
    ref = {c.id: sorted(c.event_ids) for c in base}
    for seed in range(3):
        evs = [snapshot.event_from_dict(e) for e in snap["events"].values()]
        random.Random(seed).shuffle(evs)
        cands, _ = entities.resolve(evs)
        assert {c.id: sorted(c.event_ids) for c in cands} == ref


def test_reviewed_pairs_are_applied():
    snap = json.loads((SRC / B).read_text(encoding="utf-8"))
    events = [snapshot.event_from_dict(e) for e in snap["events"].values()]
    cands, queue = entities.resolve(events)
    review = entities.load_pair_review()
    decided = {
        frozenset((a.lower(), b.lower())) for a, b, *_ in review["same"] + review["different"]
    }
    assert not [q for q in queue if frozenset((q["a"].lower(), q["b"].lower())) in decided]
    names = {n.lower() for c in cands for n in [c.name, *c.aliases]}
    keys = {c.id: {n.lower() for n in [c.name, *c.aliases]} for c in cands}
    for a, b, _ in review["same"]:
        if a.lower() in names and b.lower() in names:
            assert any({a.lower(), b.lower()} <= ks for ks in keys.values()), (a, b)


@pytest.mark.parametrize("name", [A, B])
def test_snapshot_invariants(rescored, name):
    s = rescored[name]
    cands = s["candidates"]
    # строки доз без названия вещества и физраствор не считаются веществами
    import re

    dose = re.compile(r"^[\d.,\s~–-]+\s*(ng|mg|mcg|µg|μg|g|ml|mu|iu|u|%\s*bsa|%)(/\w+)?$")
    assert not [
        c["name"]
        for c in cands.values()
        if dose.match(c["name"].lower()) or "saline" in c["name"].lower()
    ]
    events = s["events"]
    for c in cands.values():
        assert c["event_ids"], c["id"]
        assert all(e in events for e in c["event_ids"])
        q = c["score"]["scale"]
        assert 0 <= q["s_min"] <= q["s_max"] <= 100
        stopped = any(
            x["kind"] == "stop" and x["route"] == "все" for x in c["score"].get("constraints") or []
        )
        # приоритет хранится с точностью до десятых, нижняя граница до сотых
        assert abs(c["score"]["priority"] - (0.0 if stopped else q["s_min"])) <= 0.051, c["id"]
    # выпуск: допущенные, с показанием и фазой, по убыванию приоритета, не больше пяти
    rel = [cands[i] for i in s["release"]]
    assert len(rel) <= 5
    assert all(c.get("eligible", True) and c["conditions"] and c["max_phase"] for c in rel)
    prios = [c["score"]["priority"] for c in rel]
    assert prios == sorted(prios, reverse=True)
    if rel:
        floor = prios[-1]
        start, end = date.fromisoformat(s["period"]["from"]), date.fromisoformat(s["period"]["to"])
        for c in cands.values():
            if c["id"] in s["release"] or not c.get("eligible", True):
                continue
            if not (c["conditions"] and c["max_phase"]):
                continue
            in_period = any(
                start.isoformat() <= (events[e].get("event_date") or "")[:10] <= end.isoformat()
                for e in c["event_ids"]
            )
            if in_period:
                assert c["score"]["priority"] <= floor + 1e-9, (
                    c["id"],
                    c["score"]["priority"],
                    floor,
                )


def test_diff_is_consistent(rescored):
    a, b = rescored[A], rescored[B]
    d = snapshot.diff(a, b)
    assert set(d["new_in_release"]) <= set(b["release"])
    assert set(d["dropped_from_release"]) <= set(a["release"])
    same = snapshot.diff(b, b)
    assert not same["new_in_release"] and not same["dropped_from_release"]


def test_as_known_mode_drops_later_publications():
    snap = json.loads((SRC / B).read_text(encoding="utf-8"))
    events = [snapshot.event_from_dict(e) for e in snap["events"].values()]
    end = date(2026, 11, 15)
    built = snapshot.build_snapshot(
        events,
        {"ctgov": {"records": 1}},
        date(2026, 10, 1),
        end,
        "проверка",
        as_known=True,
        log=lambda *a: None,
    )
    kept = [snapshot.event_from_dict(e) for e in built["events"].values()]
    assert kept and all(known_on(e, end) for e in kept)
    assert len(kept) < len(events)


# ---------- все маршруты API на настоящих данных ----------


@pytest.fixture(scope="module")
def api_client(rescored, tmp_path_factory):
    d = tmp_path_factory.mktemp("api")
    for name, snap in rescored.items():
        (d / name).write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    old = snapshot.DEFAULT_OUT
    snapshot.DEFAULT_OUT = d
    radar_api._load.cache_clear()
    with TestClient(app) as c:
        yield c
    snapshot.DEFAULT_OUT = old
    radar_api._load.cache_clear()


V = "/api/v1/radar"


@pytest.mark.parametrize("name", [A, B])
def test_api_every_candidate_and_dossier(api_client, rescored, name):
    s = rescored[name]
    r = api_client.get(f"{V}/snapshots/{name}?limit=50")
    assert r.status_code == 200
    total = api_client.get(f"{V}/snapshots/{name}/candidates?limit=1").json()["total"]
    seen = []
    for off in range(0, total, 500):
        page = api_client.get(f"{V}/snapshots/{name}/candidates?limit=500&offset={off}").json()
        seen += [x["id"] for x in page["items"]]
    assert len(seen) == total == len(set(seen))
    rnd = random.Random(1)
    ids = list(
        dict.fromkeys(
            s["release"]
            + list((s.get("watchlist") or {}).values())
            + rnd.sample(seen, min(120, len(seen)))
        )
    )
    for cid in ids:
        d = api_client.get(f"{V}/snapshots/{name}/candidates/{cid}/dossier")
        assert d.status_code == 200, cid
        body = d.json()
        assert body["candidate"]["id"] == cid and "sections" in body and body["technology"]["entry"]
        md = api_client.get(f"{V}/snapshots/{name}/candidates/{cid}/dossier?format=md")
        assert md.status_code == 200 and md.json()["markdown"].startswith("#")
        rc = api_client.post(
            f"{V}/snapshots/{name}/candidates/{cid}/recalc",
            json={"mode": "own", "scenario": "base", "overrides": {}},
        )
        assert rc.status_code in (200, 422), (cid, rc.status_code)


@pytest.mark.parametrize("name", [A, B])
def test_api_filters_and_events(api_client, name):
    for action in (
        "разработка",
        "лицензирование",
        "производство",
        "наблюдать",
        "снизить приоритет",
    ):
        r = api_client.get(
            f"{V}/snapshots/{name}/candidates", params={"action": action, "limit": 500}
        ).json()
        assert all(x["action"] == action for x in r["items"])
    for country in ("US", "JP", "CN"):
        r = api_client.get(
            f"{V}/snapshots/{name}/candidates", params={"country": country, "limit": 500}
        ).json()
        assert all(country in x["countries"] for x in r["items"])
        ev = api_client.get(
            f"{V}/snapshots/{name}/events", params={"country": country, "limit": 200}
        ).json()
        assert all(country in x["countries"] for x in ev["items"])
    pot = api_client.get(
        f"{V}/snapshots/{name}/candidates", params={"sort": "potential", "limit": 50}
    ).json()
    release = {c["id"] for c in api_client.get(f"{V}/snapshots/{name}?limit=10").json()["release"]}
    assert all(x["queue"]["s_max"] >= 80 and x["id"] not in release for x in pot["items"])
    types = api_client.get(f"{V}/snapshots/{name}/events?limit=1").json()["types"]
    for t in types:
        ev = api_client.get(f"{V}/snapshots/{name}/events", params={"type": t, "limit": 200}).json()
        assert all(x["type"] == t for x in ev["items"])
    assert (
        api_client.get(f"{V}/snapshots/{name}/candidates", params={"sort": "чушь"}).status_code
        == 422
    )


def test_api_compare_and_misc(api_client):
    r = api_client.get(f"{V}/snapshots/{B}/diff/{A}")
    assert r.status_code == 200
    assert api_client.get(f"{V}/snapshots/нет_такого.json").status_code == 404
    assert api_client.get(f"{V}/snapshots/{B}/candidates/нет_такого/dossier").status_code == 404
    assert api_client.get(f"{V}/case/reference").json()["rf_2025"]
    rnd = random.Random(3)
    for _ in range(300):
        scores = {
            d: rnd.choice([None, rnd.randint(0, 4)])
            for d in ("clinical", "access", "competition", "economics", "rights", "execution")
        }
        res = api_client.post(f"{V}/scale", json={"scores": scores}).json()
        assert 0 <= res["s_min"] <= res["s_max"] <= 100
    for bad in (
        {"date_from": "2026-11-10", "date_to": "2026-11-01"},
        {"date_from": "2020-01-01", "date_to": "2026-11-01"},
        {"date_from": "2026-11-01", "date_to": "2099-01-01"},
    ):
        assert api_client.post(f"{V}/runs", json={**bad, "mode": "replay"}).status_code == 422
