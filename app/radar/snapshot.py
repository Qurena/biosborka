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

from app.radar import case_reference, entities, scoring
from app.radar import enrich as enrich_mod
from app.radar import events as ev_mod
from app.radar.models import Event, Source
from app.radar.sources import ctgov, manual, openfda
from app.radar.sources.http import utc_now_iso

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "snapshots"
DEFAULT_CACHE = ROOT / "data" / "radar_cache"
MANUAL_EVENTS = ROOT / "radar_inputs" / "manual_events.json"
RF_CONTEXT = ROOT / "radar_inputs" / "rf_context.json"
WATCH_FROM = date(1990, 1, 1)
ENRICH_CACHE = ROOT / "data" / "enrich_cache"
ENRICH_TOP = 80  # сколько кандидатов из верха рейтинга обогащать открытыми данными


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
    # Список отслеживания команды: история исследований до конца периода (as-of), без фильтра
    # по фазе — чтобы досье BMS-986365 / MariTide были в каждом срезе.
    t0 = time.perf_counter()
    wl_events, wl_ids, by_nct = [], [], {}
    try:
        watch = case_reference.load_watchlist()
        by_nct = {n: w["key"] for w in watch for n in w.get("nct_ids", [])}
        wl_ids = sorted(by_nct)
        for raw in ctgov.fetch_by_ids(wl_ids, cache_dir=cache):
            for e in ev_mod.ctgov_events(raw, WATCH_FROM, end):
                e.details["watchlist"] = by_nct.get(e.details.get("nct_id"))
                wl_events.append(e)
        stats["watchlist"] = {"nct_ids": wl_ids, "events": len(wl_events),
                              "seconds": round(time.perf_counter() - t0, 1)}
    except Exception as exc:  # источник недоступен — видно в отчёте
        stats["watchlist"] = {"nct_ids": wl_ids, "error": f"{type(exc).__name__}: {exc}"}
    events.extend(wl_events)
    log(f"watchlist: {len(wl_events)} событий")
    rows = manual.load_manual_events(MANUAL_EVENTS)
    man = ev_mod.manual_events(rows, start, end, utc_now_iso())
    stats["manual"] = {"events": len(man), "file": str(MANUAL_EVENTS.relative_to(ROOT))}
    events.extend(man)
    # Повторы одного события (одна запись пришла дважды) не увеличивают результат.
    unique = {}
    for e in events:
        unique.setdefault(e.id, e)
    for e in unique.values():
        if e.details.get("nct_id") in by_nct:
            e.details["watchlist"] = by_nct[e.details["nct_id"]]
    stats["events_total"] = len(unique)
    stats["events_deduplicated"] = len(events) - len(unique)
    return list(unique.values()), stats


def load_rf_context() -> dict:
    if not RF_CONTEXT.exists():
        return {}
    return json.loads(RF_CONTEXT.read_text(encoding="utf-8"))


def _in_period(e: Event, start: date | None, end: date | None) -> bool:
    if start is None or end is None:
        return True
    d = (e.event_date or e.source.published_at or "")[:10]
    return bool(d) and start.isoformat() <= d <= end.isoformat()


def build_release(candidates, scores, events_by_id, top_n=5, novel_only=True,
                  start: date | None = None, end: date | None = None):
    """Топ кандидатов периода. Нужен хотя бы один факт с датой внутри периода: история
    отслеживаемых исследований (watchlist) сама по себе в выпуск не попадает."""
    pool = []
    for c in candidates:
        s = scores[c.id]
        if not any(_in_period(events_by_id[i], start, end) for i in c.event_ids):
            continue
        if novel_only and (not c.novel or (c.known_approved_us and "approval" not in
                                           {events_by_id[i].type for i in c.event_ids})):
            continue
        pool.append((s["priority"], c.id))
    pool.sort(key=lambda x: (-x[0], x[1]))
    return [cid for _, cid in pool[:top_n]]


def run(start: date, end: date, out_dir: Path = DEFAULT_OUT, cache: Path | None = DEFAULT_CACHE,
        max_pages=None, label: str | None = None, previous: Path | None = None, log=print,
        enrich_top: int = ENRICH_TOP) -> Path:
    started = utc_now_iso()
    events, stats = collect_events(start, end, cache, max_pages, log)
    enricher = None
    if enrich_top:
        def enricher(cands, scores, always, events_by_id):
            return enrich_mod.enrich(cands, scores, ENRICH_CACHE, top_n=enrich_top,
                                     always=always, log=log, events_by_id=events_by_id)
    snap = build_snapshot(events, stats, start, end, label, started,
                          rf_context=load_rf_context(), enricher=enricher)
    if previous:
        snap["changes"] = diff(json.loads(previous.read_text(encoding="utf-8")), snap)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"radar_{start.isoformat()}_{end.isoformat()}.json"
    path.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"срез: {path} — {snap['counts']['events']} событий, "
        f"{snap['counts']['candidates']} кандидатов, выпуск {snap['release']}")
    return path


def build_snapshot(events, stats, start: date, end: date, label=None, started=None,
                   rf_context: dict | None = None, watchlist: list[dict] | None = None,
                   enricher=None) -> dict:
    """Чистая сборка среза из событий (без сети) — используется в run() и в тестах."""
    started = started or utc_now_iso()
    candidates, review = entities.resolve(events)
    events_by_id = {e.id: e for e in events}
    profile = scoring.load_profile()
    cand_dicts = {c.id: c.to_dict() for c in candidates}
    rf_ctx = case_reference.resolve_context(cand_dicts, rf_context or {})
    for c in candidates:
        override = rf_ctx.get(c.id, {}).get("modality")
        if override and override != c.modality:
            why = rf_ctx[c.id].get("modality_source", "radar_inputs/rf_context.json")
            c.flags.append(f"модальность задана вручную: {c.modality} → {override} ({why})")
            c.modality = override
    scores = scoring.score_all(candidates, events_by_id, profile, rf_ctx)
    watch = {}
    for w in (watchlist if watchlist is not None else case_reference.load_watchlist()):
        cid = case_reference.find_candidate(cand_dicts, w.get("aliases", []))
        if cid:
            watch[w["key"]] = cid
    enrichment: dict = {}
    if enricher is not None:
        # Обогащаем открытыми данными то, что важно для решения, и пересчитываем оценку.
        enrichment, enr_stats = enricher(candidates, scores, set(watch.values()), events_by_id)
        stats = {**stats, "enrichment": enr_stats}
        for c in candidates:
            ch = (enrichment.get(c.id) or {}).get("chembl") or {}
            mod = ch.get("modality")
            if mod and mod != c.modality and not rf_ctx.get(c.id, {}).get("modality"):
                c.flags.append(f"тип молекулы уточнён по ChEMBL: {c.modality} → {mod}")
                c.modality = mod
        for cid, enr in enrichment.items():
            rf_ctx[cid] = {**rf_ctx.get(cid, {}), "enrichment": enr}
        scores = scoring.score_all(candidates, events_by_id, profile, rf_ctx)
    release = build_release(candidates, scores, events_by_id, start=start, end=end)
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
        "watchlist": watch,
        "rf_context_keys": sorted(k for k, v in rf_ctx.items() if set(v) - {"enrichment"}),
        "enrichment": enrichment,
        "candidates": {c.id: {**c.to_dict(), "score": scores[c.id]} for c in candidates},
        "events": {e.id: e.to_dict() for e in events},
        "manual_review": review,
    }
    return snap


def diff(prev: dict, cur: dict) -> dict:
    """Изменения между срезами: новые кандидаты, сдвиги приоритета и их причинные события."""
    changes = []
    for cid, c in cur["candidates"].items():
        # в отчёт об изменениях идут только новые молекулы (как в выпуске), не дженерики
        if not c.get("novel", True) or c.get("known_approved_us"):
            continue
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
    # сначала сменившие маршрут, затем по величине сдвига; новые — по приоритету
    def order(x):
        route_kept = x["action_before"] is None or x["action_before"] == x["action_after"]
        size = abs(x["delta"]) if x["delta"] is not None else x["priority_after"]
        return route_kept, -size, x["candidate"]

    changes.sort(key=order)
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
