"""Датированный срез радара и сравнение срезов («какое событие изменило приоритет»).

Срез = (период, дата запуска, параметры) → события, кандидаты, баллы, выпуск, журнал источников.
Сырые ответы API кэшируются, поэтому повторный запуск с теми же входами даёт тот же результат.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path

from app.radar import entities, scoring
from app.radar import events as ev_mod
from app.radar.models import Event, Source
from app.radar.sources import ctgov, manual, openfda
from app.radar.sources.http import utc_now_iso

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "snapshots"
DEFAULT_CACHE = ROOT / "data" / "radar_cache"
MANUAL_EVENTS = ROOT / "radar_inputs" / "manual_events.json"
RF_CONTEXT = ROOT / "radar_inputs" / "rf_context.json"


def collect_events(start: date, end: date, cache: Path | None, max_pages=None, log=print):
    stats, events, seen_hashes = {}, [], set()
    t0 = time.perf_counter()
    raw_count = dup = 0
    for raw in ctgov.fetch_studies(start, end, cache_dir=cache, max_pages=max_pages):
        raw_count += 1
        if raw["content_hash"] in seen_hashes:
            dup += 1
            continue
        seen_hashes.add(raw["content_hash"])
        events.extend(ev_mod.ctgov_events(raw, start, end))
    stats["ctgov"] = {"records": raw_count, "duplicate_records": dup,
                      "seconds": round(time.perf_counter() - t0, 1),
                      "query": ctgov.build_query(start, end)}
    log(f"ctgov: {raw_count} записей → {len(events)} событий")
    t0 = time.perf_counter()
    fda = []
    try:
        for raw in openfda.fetch_approvals(start, end, cache_dir=cache):
            fda.extend(ev_mod.openfda_events(raw))
        stats["openfda"] = {"events": len(fda), "seconds": round(time.perf_counter() - t0, 1)}
    except Exception as exc:  # источник недоступен — видно в отчёте, срез не падает
        stats["openfda"] = {"error": f"{type(exc).__name__}: {exc}"}
    events.extend(fda)
    log(f"openfda: {len(fda)} событий")
    rows = manual.load_manual_events(MANUAL_EVENTS)
    man = ev_mod.manual_events(rows, start, end, utc_now_iso())
    stats["manual"] = {"events": len(man), "file": str(MANUAL_EVENTS.relative_to(ROOT))}
    events.extend(man)
    # Повторы одного события (одна запись пришла дважды) не увеличивают результат.
    unique = {}
    for e in events:
        unique.setdefault(e.id, e)
    stats["events_total"] = len(unique)
    stats["events_deduplicated"] = len(events) - len(unique)
    return list(unique.values()), stats


def load_rf_context() -> dict:
    if not RF_CONTEXT.exists():
        return {}
    return json.loads(RF_CONTEXT.read_text(encoding="utf-8"))


def build_release(candidates, scores, events_by_id, top_n=5, novel_only=True):
    pool = []
    for c in candidates:
        s = scores[c.id]
        if novel_only and (not c.novel or (c.known_approved_us and "approval" not in
                                           {events_by_id[i].type for i in c.event_ids})):
            continue
        pool.append((s["priority"], c.id))
    pool.sort(key=lambda x: (-x[0], x[1]))
    return [cid for _, cid in pool[:top_n]]


def run(start: date, end: date, out_dir: Path = DEFAULT_OUT, cache: Path | None = DEFAULT_CACHE,
        max_pages=None, label: str | None = None, previous: Path | None = None, log=print) -> Path:
    started = utc_now_iso()
    events, stats = collect_events(start, end, cache, max_pages, log)
    candidates, review = entities.resolve(events)
    events_by_id = {e.id: e for e in events}
    profile = scoring.load_profile()
    scores = scoring.score_all(candidates, events_by_id, profile, load_rf_context())
    release = build_release(candidates, scores, events_by_id)
    snap = {
        "schema": "biosborka.radar.snapshot/v1",
        "label": label or f"{start.isoformat()}..{end.isoformat()}",
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "run_at": started,
        "sources": stats,
        "profile_weights": profile["weights"],
        "counts": {
            "events": len(events),
            "candidates": len(candidates),
            "novel_candidates": sum(1 for c in candidates if c.novel and not c.known_approved_us),
            "manual_review_pairs": len(review),
        },
        "release": release,
        "candidates": {c.id: {**c.to_dict(), "score": scores[c.id]} for c in candidates},
        "events": {e.id: e.to_dict() for e in events},
        "manual_review": review,
    }
    if previous:
        snap["changes"] = diff(json.loads(previous.read_text(encoding="utf-8")), snap)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"radar_{start.isoformat()}_{end.isoformat()}.json"
    path.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"срез: {path} — {len(events)} событий, {len(candidates)} кандидатов, выпуск {release}")
    return path


def diff(prev: dict, cur: dict) -> dict:
    """Изменения между срезами: новые кандидаты, сдвиги приоритета и их причинные события."""
    changes = []
    for cid, c in cur["candidates"].items():
        old = prev["candidates"].get(cid)
        new_events = [e for e in c["event_ids"] if not old or e not in old["event_ids"]]
        before = old["score"]["priority"] if old else None
        after = c["score"]["priority"]
        action_changed = old is not None and old["score"]["action"] != c["score"]["action"]
        if old is None or abs(after - before) >= 1 or action_changed:
            changes.append({
                "candidate": cid,
                "name": c["name"],
                "priority_before": before,
                "priority_after": after,
                "delta": None if before is None else round(after - before, 1),
                "action_before": old["score"]["action"] if old else None,
                "action_after": c["score"]["action"],
                "caused_by": [
                    {"id": e, "type": cur["events"][e]["type"],
                     "title": cur["events"][e]["title"],
                     "event_date": cur["events"][e]["event_date"],
                     "url": cur["events"][e]["source"]["url"]}
                    for e in new_events
                ],
            })
    changes.sort(key=lambda x: -(abs(x["delta"]) if x["delta"] is not None else 999))
    return {
        "previous_label": prev.get("label"),
        "new_in_release": [c for c in cur["release"] if c not in prev.get("release", [])],
        "dropped_from_release": [c for c in prev.get("release", []) if c not in cur["release"]],
        "candidates": changes[:200],
    }


def event_from_dict(d: dict) -> Event:
    d = dict(d)
    d["source"] = Source(**d["source"])
    return Event(**d)


def as_dict(obj) -> dict:
    return asdict(obj)
