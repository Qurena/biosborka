"""Датированный срез радара и сравнение срезов («какое событие изменило приоритет»).

Срез = (период, дата запуска, параметры) → события, кандидаты, баллы, выпуск, журнал источников.
Сырые ответы API кэшируются, поэтому повторный запуск с теми же входами даёт тот же результат.
Новая сборка того же периода получает суффикс версии (`_r2`) и не перезаписывает прежнюю.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from collections import Counter
from dataclasses import asdict
from datetime import date
from pathlib import Path

from app.radar import case_reference, entities, scoring
from app.radar import enrich as enrich_mod
from app.radar import events as ev_mod
from app.radar.models import Event, Source
from app.radar.scale import WEIGHTS_VERSION
from app.radar.sources import ctgov, http, manual, openfda
from app.radar.sources.http import utc_now_iso

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "snapshots"
DEFAULT_CACHE = ROOT / "data" / "radar_cache"
MANUAL_EVENTS = ROOT / "radar_inputs" / "manual_events.json"
RF_CONTEXT = ROOT / "radar_inputs" / "rf_context.json"
WATCH_FROM = date(1990, 1, 1)
ENRICH_CACHE = ROOT / "data" / "enrich_cache"
ENRICH_TOP = 80  # сколько кандидатов из верха рейтинга обогащать открытыми данными
RESULTS_TOP = 30  # для скольких верхних кандидатов читать первичную точку из CT.gov


def collect_events(start: date, end: date, cache: Path | None, max_pages=None, log=print):
    stats, events, seen_hashes = {}, [], set()
    t0 = time.perf_counter()
    raw_count = dup = 0
    total = None
    for raw in ctgov.fetch_studies(start, end, cache_dir=cache, max_pages=max_pages):
        raw_count += 1
        total = raw.get("total", total)
        if raw["content_hash"] in seen_hashes:
            dup += 1
            continue
        seen_hashes.add(raw["content_hash"])
        events.extend(ev_mod.ctgov_events(raw, start, end))
    stats["ctgov"] = {
        "records": raw_count,
        "duplicate_records": dup,
        "total_reported": total,
        "partial": bool(total and raw_count < total),
        "seconds": round(time.perf_counter() - t0, 1),
        "query": ctgov.build_query(start, end),
        "status": "checked",
        "coverage": "центры исследований в США, Японии и Китае (CT.gov)",
    }
    log(f"ctgov: {raw_count} записей → {len(events)} событий")
    t0 = time.perf_counter()
    fda = []
    try:
        for raw in openfda.fetch_approvals(start, end, cache_dir=cache):
            fda.extend(ev_mod.openfda_events(raw))
        stats["openfda"] = {
            "events": len(fda),
            "seconds": round(time.perf_counter() - t0, 1),
            "status": "checked",
            "coverage": "решения FDA (США)",
        }
    except Exception as exc:  # источник недоступен — видно в отчёте, срез не падает
        stats["openfda"] = {"error": f"{type(exc).__name__}: {exc}", "status": "error"}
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
        stats["watchlist"] = {
            "nct_ids": wl_ids,
            "events": len(wl_events),
            "seconds": round(time.perf_counter() - t0, 1),
            "status": "checked",
        }
    except Exception as exc:  # источник недоступен — видно в отчёте
        stats["watchlist"] = {
            "nct_ids": wl_ids,
            "error": f"{type(exc).__name__}: {exc}",
            "status": "error",
        }
    events.extend(wl_events)
    log(f"watchlist: {len(wl_events)} событий")
    rows = manual.load_manual_events(MANUAL_EVENTS)
    man = ev_mod.manual_events(rows, start, end, utc_now_iso())
    stats_drafts = manual.drafts(rows)
    # Пустой файл ручного ввода не означает «проверили, событий нет» (R08, W06).
    stats["manual"] = {
        "events": len(man),
        "file": str(MANUAL_EVENTS.relative_to(ROOT)),
        "status": "has_events" if man else "not_checked",
        "coverage": "национальные регуляторы Японии и Китая вносятся вручную",
        "drafts": stats_drafts,
    }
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


# служебные поля: по ним не судим, нашёл ли источник что-то
_META_KEYS = {"checked_at", "fetched_at", "query", "url", "error", "source", "sources", "errors"}


def has_data(v) -> bool:
    """Есть ли в ответе источника данные: не пусто, не ноль, не только служебные поля."""
    if v is None or v is False or v == 0 or v == "":
        return False
    if isinstance(v, dict):
        return any(has_data(x) for k, x in v.items() if k not in _META_KEYS and k != "carried")
    if isinstance(v, list):
        return any(has_data(x) for x in v)
    return True


def carry_forward(prev: dict, cur: dict) -> int:
    """Перенести данные по молекулам, которые новый запуск не нашёл и ничем не заменил.

    Источник мог не ответить, поиск мог ничего не дать, молекула могла выпасть из списка
    обогащения. Тогда в досье остаётся прошлое значение, а в `carried` записывается дата,
    на которую оно было найдено. Новые непустые данные всегда важнее старых.
    """
    enr = cur.setdefault("enrichment", {})
    found_on = (prev.get("period") or {}).get("to") or (prev.get("run_at") or "")[:10]
    moved = 0
    for cid, old in (prev.get("enrichment") or {}).items():
        if cid not in cur.get("candidates", {}) or not isinstance(old, dict):
            continue
        slot = enr.setdefault(cid, {"sources": [], "errors": []})
        old_carried = old.get("carried") or {}
        carried = dict(slot.get("carried") or {})
        for k, v in old.items():
            if k in ("sources", "errors", "carried") or not has_data(v):
                continue
            new = slot.get(k)
            if not has_data(new):
                slot[k] = v
                carried[k] = old_carried.get(k) or found_on
                moved += 1
            elif isinstance(new, dict) and isinstance(v, dict):
                for sk, sv in v.items():
                    if sk in _META_KEYS or not has_data(sv) or has_data(new.get(sk)):
                        continue
                    new[sk] = sv
                    key = f"{k}.{sk}"
                    carried[key] = old_carried.get(key) or old_carried.get(k) or found_on
                    moved += 1
        if carried:
            slot["carried"] = carried
    return moved


def _sha(obj) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _in_period(e: Event, start: date | None, end: date | None) -> bool:
    if start is None or end is None:
        return True
    d = (e.event_date or e.source.published_at or "")[:10]
    return bool(d) and start.isoformat() <= d <= end.isoformat()


def eligibility(c, evs: list[Event]) -> tuple[bool, str]:
    """Одно правило для выпуска, каталога и сравнения (W01): новая молекула или вещество,
    впервые одобренное FDA в этом окне. Возвращает (проходит, причина исключения)."""
    has_approval = any(e.type == "approval" for e in evs)
    if not c.novel:
        return False, "нет кода разработки или основы МНН: вероятно, старый препарат"
    if c.known_approved_us and not has_approval:
        return False, "уже одобрен в США до окна"
    return True, ""


def context_as_of(ctx: dict, cutoff: date) -> dict:
    """Ручной контекст на дату: внешние сообщения и прочтения точки позже даты — отброшены."""
    out = {}
    c = cutoff.isoformat()
    for key, val in ctx.items():
        if not isinstance(val, dict):
            out[key] = val
            continue
        v = dict(val)
        if "external_signals" in v:
            v["external_signals"] = [
                x for x in v["external_signals"] if (x.get("date") or "")[:10] <= c
            ]
        ro = v.get("clinical_readout")
        if ro and (ro.get("date") or "")[:10] > c:
            v.pop("clinical_readout")
        out[key] = v
    return out


def build_release(
    candidates,
    scores,
    events_by_id,
    top_n=5,
    novel_only=True,
    start: date | None = None,
    end: date | None = None,
):
    """Топ кандидатов периода. Нужен хотя бы один факт с датой внутри периода: история
    отслеживаемых исследований (watchlist) сама по себе в выпуск не попадает."""
    pool = []
    for c in candidates:
        s = scores[c.id]
        evs = [events_by_id[i] for i in c.event_ids]
        if not any(_in_period(e, start, end) for e in evs):
            continue
        if novel_only and not eligibility(c, evs)[0]:
            continue
        # В выпуск идут кандидаты с известным показанием и стадией: без них досье
        # открывается с пустыми полями. Неполные остаются в общем списке кандидатов.
        if not any(x.strip() for x in c.conditions) or not c.max_phase:
            continue
        pool.append((s["priority"], c.id))
    pool.sort(key=lambda x: (-x[0], x[1]))
    return [cid for _, cid in pool[:top_n]]


def snapshot_path(out_dir: Path, start: date, end: date, version: str | None = None) -> Path:
    suffix = f"_{version}" if version else ""
    return out_dir / f"radar_{start.isoformat()}_{end.isoformat()}{suffix}.json"


def next_version(out_dir: Path, start: date, end: date) -> str:
    n = 2
    while os.path.lexists(snapshot_path(out_dir, start, end, f"r{n}")):
        n += 1
    return f"r{n}"


def write_atomic(path: Path, data: dict) -> None:
    """Опубликовать готовый файл целиком, сохранив уже существующую версию."""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, mode="w", encoding="utf-8", delete=False
        ) as file:
            tmp = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=1)
        os.link(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def write_atomic_replace(path: Path, data: dict) -> None:
    """Перезаписать только что собранный файл целиком (служебная правка ежедневного среза)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def publish_snapshot(
    snap: dict, out_dir: Path, version: str | None = None, *, new_revision: bool = False
) -> Path:
    start = date.fromisoformat(snap["period"]["from"])
    end = date.fromisoformat(snap["period"]["to"])
    path = snapshot_path(out_dir, start, end, version)
    out_dir.mkdir(parents=True, exist_ok=True)
    label = snap["label"]
    while True:
        if version is None and (new_revision or os.path.lexists(path)):
            chosen = next_version(out_dir, start, end)
            path = snapshot_path(out_dir, start, end, chosen)
        else:
            chosen = version or "r1"
        snap["id"], snap["version"] = path.name, chosen
        if new_revision:
            snap["label"] = f"{label} · {chosen}"
        try:
            write_atomic(path, snap)
        except FileExistsError:
            if version is not None:
                message = f"Версия {path.name} уже существует. Выберите новую."
                raise FileExistsError(message) from None
        else:
            return path


def run(
    start: date,
    end: date,
    out_dir: Path = DEFAULT_OUT,
    cache: Path | None = DEFAULT_CACHE,
    max_pages=None,
    label: str | None = None,
    previous: Path | None = None,
    log=print,
    enrich_top: int = ENRICH_TOP,
    version: str | None = None,
    offline: bool = False,
    results_top: int = RESULTS_TOP,
    as_known: bool = False,
) -> Path:
    """Сборка среза. offline=True — повтор по сохранённым ответам реестров (без сети)."""
    if version is not None and os.path.lexists(snapshot_path(out_dir, start, end, version)):
        raise FileExistsError(f"Версия {version} для периода {start}…{end} уже существует.")
    started = utc_now_iso()
    prev = json.loads(previous.read_text(encoding="utf-8")) if previous else None
    enricher = None
    if enrich_top:

        def enricher(cands, scores, always, events_by_id):
            return enrich_mod.enrich(
                cands,
                scores,
                ENRICH_CACHE,
                top_n=enrich_top,
                always=always,
                log=log,
                events_by_id=events_by_id,
            )

    with http.cache_only(offline):
        events, stats = collect_events(start, end, cache, max_pages, log)
        stats["mode"] = "replay" if offline else "fetch"
        snap = build_snapshot(
            events,
            stats,
            start,
            end,
            label,
            started,
            rf_context=load_rf_context(),
            enricher=enricher,
            results=(lambda nct: ctgov.fetch_results(nct, cache)) if results_top else None,
            results_top=results_top,
            log=log,
            as_known=as_known,
            previous_snap=prev,
        )
    if previous:
        snap["previous"] = previous.name
        snap["changes"] = diff(prev, snap)
    path = publish_snapshot(snap, out_dir, version)
    log(
        f"срез: {path} — {snap['counts']['events']} событий, "
        f"{snap['counts']['candidates']} кандидатов, выпуск {snap['release']}"
    )
    return path


def _attach_results(candidates, scores, events_by_id, fetch, top: int, always: set, log=print):
    """Для верха рейтинга с размещёнными результатами читаем первичную точку CT.gov."""
    ranked = sorted(candidates, key=lambda c: -scores[c.id]["priority"])[:top]
    picked = {c.id for c in ranked} | set(always)
    read = failed = 0
    for c in candidates:
        if c.id not in picked:
            continue
        for i in c.event_ids:
            e = events_by_id[i]
            if e.type != "results_posted" or e.details.get("primary_outcome") is not None:
                continue
            nct = e.details.get("nct_id")
            try:
                raw = fetch(nct)
                po = ctgov.primary_outcome(raw["record"]) or {"status": "not_found"}
                po["fetched_at"] = raw["fetched_at"]
                read += 1
            except http.Offline as exc:
                po = {"status": "not_checked", "error": str(exc)}
                failed += 1
            except Exception as exc:  # источник недоступен — пометка в событии
                po = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
                failed += 1
            e.details["primary_outcome"] = po
    log(f"первичные точки: прочитано {read}, без ответа {failed}")
    return read, failed


def build_snapshot(
    events,
    stats,
    start: date,
    end: date,
    label=None,
    started=None,
    rf_context: dict | None = None,
    watchlist: list[dict] | None = None,
    enricher=None,
    results=None,
    results_top: int = RESULTS_TOP,
    log=print,
    as_known: bool = False,
    previous_snap: dict | None = None,
) -> dict:
    """Чистая сборка среза из событий (без сети) — используется в run() и в тестах.

    as_known=True — режим «что было публично известно на дату окончания периода»: события,
    опубликованные позже, и внешние сообщения с более поздней датой отбрасываются."""
    started = started or utc_now_iso()
    mode = {
        "kind": "retrospective",
        "label": "Ретроспективный обзор на сегодня",
        "note": "Поля записей (статус, наличие результатов) взяты на день загрузки.",
    }
    if as_known:
        before = len(events)
        events = [e for e in events if ev_mod.known_on(e, end)]
        rf_context = context_as_of(rf_context or {}, end)
        mode = {
            "kind": "as_known",
            "cutoff": end.isoformat(),
            "label": f"Что было публично известно на {end.strftime('%d.%m.%Y')}",
            "dropped_events": before - len(events),
            "note": "Отброшены события и сообщения, опубликованные после даты отсечения. "
            "Текущие поля записи CT.gov (статус, результаты) архив версий не "
            "восстанавливает: они могут описывать более позднее состояние.",
        }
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
    as_of = end.isoformat()
    scores = scoring.score_all(candidates, events_by_id, profile, rf_ctx, as_of)
    watch = {}
    for w in watchlist if watchlist is not None else case_reference.load_watchlist():
        cid = case_reference.find_candidate(cand_dicts, w.get("aliases", []))
        if cid:
            watch[w["key"]] = cid
    enrichment: dict = {}
    if enricher is not None:
        # Обогащаем открытыми данными то, что важно для решения, и пересчитываем оценку.
        from app.radar.watch import subscriptions

        # подписки команды дообогащаются всегда, чтобы оповещения о публикациях и патентах работали
        always = set(watch.values()) | {x["id"] for x in subscriptions()}
        enrichment, enr_stats = enricher(candidates, scores, always, events_by_id)
        stats = {**stats, "enrichment": enr_stats}
        for c in candidates:
            ch = (enrichment.get(c.id) or {}).get("chembl") or {}
            mod = ch.get("modality")
            if mod and mod != c.modality and not rf_ctx.get(c.id, {}).get("modality"):
                c.flags.append(f"тип молекулы уточнён по ChEMBL: {c.modality} → {mod}")
                c.modality = mod
        for cid, enr in enrichment.items():
            rf_ctx[cid] = {**rf_ctx.get(cid, {}), "enrichment": enr}
        scores = scoring.score_all(candidates, events_by_id, profile, rf_ctx, as_of)
    if previous_snap is not None and not as_known:
        # что прошлый срез уже нашёл, а этот запуск не нашёл, остаётся в досье с датой находки
        moved = carry_forward(previous_snap, {"candidates": cand_dicts, "enrichment": enrichment})
        if moved:
            for cid, enr in enrichment.items():
                rf_ctx[cid] = {**rf_ctx.get(cid, {}), "enrichment": enr}
            scores = scoring.score_all(candidates, events_by_id, profile, rf_ctx, as_of)
            stats = {**stats, "carried_fields": moved}
    if results is not None:
        read, failed = _attach_results(
            candidates, scores, events_by_id, results, results_top, set(watch.values()), log
        )
        status = "checked"
        if failed and not read:
            status = "not_checked" if http.is_cache_only() else "error"
        stats = {
            **stats,
            "results": {"read": read, "failed": failed, "status": status, "partial": bool(failed)},
        }
    release = build_release(candidates, scores, events_by_id, start=start, end=end)
    elig = {}
    for c in candidates:
        ok, why = eligibility(c, [events_by_id[i] for i in c.event_ids])
        elig[c.id] = (ok, why)
    manual_ctx = {
        cid: {k: v for k, v in ctx.items() if k != "enrichment"}
        for cid, ctx in rf_ctx.items()
        if set(ctx) - {"enrichment"}
    }
    snap = {
        "schema": "biosborka.radar.snapshot/v2",
        "label": label or f"{start.isoformat()}..{end.isoformat()}",
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "run_at": started,
        "mode": mode,
        "method": {
            "version": scoring.METHOD_VERSION,
            "weights": WEIGHTS_VERSION,
            "rf_context_sha": _sha(rf_context or {}),
            "events_sha": _sha(sorted(events_by_id)),
        },
        "sources": stats,
        "profile_weights": profile["weights"],
        "counts": {
            "events": len(events),
            "candidates": len(candidates),
            # Сигнал новизны: код разработки или основа МНН (до проверки одобрения в США).
            "novel_signal": sum(1 for c in candidates if c.novel),
            # Прошли правило новых кандидатов: то же правило, что у выпуска и каталога.
            "novel_candidates": sum(1 for ok, _ in elig.values() if ok),
            "manual_review_pairs": len(review),
            "manual_review_conflicts": sum(1 for r in review if r.get("kind") == "conflict"),
        },
        "release": release,
        "watchlist": watch,
        "rf_context_keys": sorted(manual_ctx),
        # Ручной контекст закрепляется в срезе: старое досье не меняется при правке файла.
        "rf_context": manual_ctx,
        "enrichment": enrichment,
        "candidates": {
            c.id: {
                **c.to_dict(),
                "eligible": elig[c.id][0],
                "excluded_why": elig[c.id][1],
                "score": scores[c.id],
            }
            for c in candidates
        },
        "events": {e.id: e.to_dict() for e in events},
        "manual_review": review,
    }
    return snap


AXIS_CAUSE = {
    "competition": "группа сравнения",
    "clinical": "событие кандидата",
    "rights": "уточнение данных",
    "rf_need": "уточнение данных",
    "feasibility": "метод или словарь",
}


def _causes(old: dict, cur: dict, new_events: list[str], prev_method, cur_method) -> list[dict]:
    """Разложение изменения приоритета на факторы (R06, W05). Причиной называем только то,
    что подтверждено пересчётом: изменившуюся ось и её основание."""
    if old is None:
        return [
            {
                "kind": "new",
                "label": "Впервые в выпуске",
                "detail": "В предыдущем срезе записи не было.",
            }
        ]
    out = []
    ax_old, ax_new = old["score"].get("axes", {}), cur["score"].get("axes", {})
    for k, a in ax_new.items():
        b = ax_old.get(k) or {}
        if a.get("value") != b.get("value"):
            kind = AXIS_CAUSE.get(k, "уточнение данных")
            if k == "competition" and a.get("basis") == "proxy" and not new_events:
                kind = "состав выборки"
            elif k == "clinical" and not new_events:
                kind = "уточнение данных"
            out.append(
                {
                    "kind": kind,
                    "axis": k,
                    "before": b.get("value"),
                    "after": a.get("value"),
                    "why_before": b.get("why"),
                    "why_after": a.get("why"),
                }
            )
    if prev_method != cur_method:
        out.append({"kind": "метод или словарь", "detail": f"{prev_method} → {cur_method}"})
    if old["score"].get("action_source") != cur["score"].get("action_source"):
        out.append(
            {
                "kind": "ручное решение",
                "detail": f"{old['score'].get('action_source')} → "
                f"{cur['score'].get('action_source')}",
            }
        )
    if not out:
        out.append(
            {
                "kind": "причина не установлена",
                "detail": "Оси совпадают, сдвиг даёт округление или покрытие.",
            }
        )
    return out


def diff(prev: dict, cur: dict) -> dict:
    """Изменения между срезами: новые кандидаты, сдвиги приоритета и их подтверждённые
    причины. События, совпавшие по времени, причиной не называются (W05)."""
    changes = []
    prev_method = (prev.get("method") or {}).get("version", "до 2026-12-01")
    cur_method = (cur.get("method") or {}).get("version")
    for cid, c in cur["candidates"].items():
        if not c.get("eligible", c.get("novel", True) and not c.get("known_approved_us")):
            continue
        old = prev["candidates"].get(cid)
        new_events = [e for e in c["event_ids"] if not old or e not in old["event_ids"]]
        before = old["score"]["priority"] if old else None
        after = c["score"]["priority"]
        action_changed = old is not None and old["score"]["action"] != c["score"]["action"]
        if old is None or abs(after - before) >= 1 or action_changed:
            kind = "new" if old is None else "action" if action_changed else "priority"
            changes.append(
                {
                    "candidate": cid,
                    "name": c["name"],
                    "kind": kind,
                    "priority_before": before,
                    "priority_after": after,
                    "delta": None if before is None else round(after - before, 1),
                    "action_before": old["score"]["action"] if old else None,
                    "action_after": c["score"]["action"],
                    "causes": _causes(old, c, new_events, prev_method, cur_method),
                    # события окна: появились в этот период, причинная связь не утверждается
                    "caused_by": [
                        {
                            "id": e,
                            "type": cur["events"][e]["type"],
                            "title": cur["events"][e]["title"],
                            "event_date": cur["events"][e]["event_date"],
                            "url": cur["events"][e]["source"]["url"],
                        }
                        for e in new_events
                    ],
                }
            )

    def order(x):
        route_kept = x["action_before"] is None or x["action_before"] == x["action_after"]
        size = abs(x["delta"]) if x["delta"] is not None else x["priority_after"]
        return route_kept, -size, x["candidate"]

    changes.sort(key=order)
    return {
        "previous_label": prev.get("label"),
        "previous_id": prev.get("id"),
        "previous_method": prev_method,
        "method": cur_method,
        "new_in_release": [c for c in cur["release"] if c not in prev.get("release", [])],
        "dropped_from_release": [c for c in prev.get("release", []) if c not in cur["release"]],
        "total": len(changes),
        "candidates": changes,
    }


def _comparison_status(candidate: dict | None, released: bool) -> dict | None:
    if candidate is None:
        return None
    score = candidate["score"]
    return {
        "priority": score["priority"],
        "action": score["action"],
        "status": score.get("status"),
        "eligible": candidate.get(
            "eligible", candidate.get("novel", True) and not candidate.get("known_approved_us")
        ),
        "excluded_why": candidate.get("excluded_why") or None,
        "in_release": released,
    }


def _comparison_events(snap: dict, candidate: dict | None) -> dict:
    return {
        eid: snap["events"][eid]
        for eid in (candidate or {}).get("event_ids", [])
        if eid in snap["events"]
    }


def _comparison_event(event: dict) -> dict:
    source = event["source"]
    details = event.get("details") or {}
    return {
        "type": event["type"],
        "title": event["title"],
        "phase": event.get("phase"),
        "status": details.get("overall_status"),
        "stop_reason": event.get("stop_reason"),
        "event_date": event.get("event_date"),
        "date_basis": details.get("date_basis"),
        "url": source.get("url"),
        "record_id": source.get("record_id"),
        "published_at": source.get("published_at"),
        "fetched_at": source.get("fetched_at"),
    }


def _comparison_event_edits(before: dict, after: dict) -> list[dict]:
    """Не считаем повторную загрузку тем же источником новым событием."""
    edits = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if old and new:
            old_facts = {k: v for k, v in old.items() if k != "source"}
            new_facts = {k: v for k, v in new.items() if k != "source"}
            old_source = {k: v for k, v in old["source"].items() if k != "fetched_at"}
            new_source = {k: v for k, v in new["source"].items() if k != "fetched_at"}
            if old_facts == new_facts and old_source == new_source:
                continue
        edits.append(
            {
                "before": _comparison_event(old) if old else None,
                "after": _comparison_event(new) if new else None,
            }
        )
    return edits


def _comparison_group(c: dict) -> tuple:
    return (c.get("areas") or [None])[0], c.get("modality")


def _comparison_factors(
    prev: dict, cur: dict, cid: str, old: dict, new: dict, group_counts: tuple[Counter, Counter]
) -> list[dict]:
    factors = []
    before_score, after_score = old["score"], new["score"]
    before_axes, after_axes = before_score.get("axes", {}), after_score.get("axes", {})
    for axis in dict.fromkeys([*before_axes, *after_axes]):
        before, after = before_axes.get(axis, {}), after_axes.get(axis, {})
        if (before.get("value"), before.get("basis")) == (after.get("value"), after.get("basis")):
            continue
        factor = {"kind": "axis", "axis": axis, "before": before, "after": after}
        if axis == "competition" and before.get("basis") == after.get("basis") == "proxy":
            old_group, new_group = _comparison_group(old), _comparison_group(new)
            counts = [group_counts[0][old_group] - 1, group_counts[1][new_group] - 1]
            if old_group != new_group or counts[0] != counts[1]:
                factor["kind"] = "sample" if old_group == new_group else "comparison_group"
                factor["comparison_counts"] = counts
        if axis == "clinical":
            old_ro = ((prev.get("rf_context") or {}).get(cid) or {}).get("clinical_readout") or {}
            new_ro = ((cur.get("rf_context") or {}).get(cid) or {}).get("clinical_readout") or {}
            if old_ro.get("primary_met") is not new_ro.get("primary_met"):
                factor["sources"] = [
                    {"url": r["url"], "label": r.get("source"), "date": r.get("date")}
                    for r in (old_ro, new_ro)
                    if r.get("url") and isinstance(r.get("primary_met"), bool)
                ]
        factors.append(factor)

    for name in ("coverage", "stop_factors"):
        if before_score.get(name) != after_score.get(name):
            factor = {
                "kind": name,
                "before": before_score.get(name),
                "after": after_score.get(name),
            }
            if name == "stop_factors":
                factor["sources"] = [
                    {"url": x["url"], "label": x.get("source"), "date": x.get("date")}
                    for score in (before_score, after_score)
                    for x in score.get("constraints", [])
                    if x.get("url") and x.get("reason") in (score.get(name) or [])
                ]
            factors.append(factor)

    team = ("decided_by", "decided_at", "action", "main_reason")
    manual = [
        {k: s.get(k) for k in team} if s.get("action_source") == "team" else None
        for s in (before_score, after_score)
    ]
    if manual[0] != manual[1]:
        factors.append({"kind": "team", "before": manual[0], "after": manual[1]})
    return factors


def compare_versions(prev: dict, cur: dict) -> list[dict]:
    """Сравнение сохранённых значений без пересчёта и причинного вывода из совпадения дат."""
    old_cands, new_cands = prev["candidates"], cur["candidates"]
    old_release, new_release = set(prev.get("release", [])), set(cur.get("release", []))
    groups = (
        Counter(map(_comparison_group, old_cands.values())),
        Counter(map(_comparison_group, new_cands.values())),
    )
    rows = []
    for cid in old_cands.keys() | new_cands.keys():
        old, new = old_cands.get(cid), new_cands.get(cid)
        before = _comparison_status(old, cid in old_release)
        after = _comparison_status(new, cid in new_release)
        if not any(s and (s["eligible"] or s["in_release"]) for s in (before, after)):
            continue
        delta = round(after["priority"] - before["priority"], 1) if before and after else None
        factors = _comparison_factors(prev, cur, cid, old, new, groups) if old and new else []
        events = _comparison_event_edits(
            _comparison_events(prev, old), _comparison_events(cur, new)
        )
        if before == after and not factors and not events:
            continue
        if before is None or after is None:
            kind = "added" if before is None else "removed"
        elif before["eligible"] != after["eligible"]:
            kind = "eligibility"
        elif before["action"] != after["action"]:
            kind = "action"
        elif before["in_release"] != after["in_release"]:
            kind = "release"
        elif delta:
            kind = "priority"
        elif factors or before != after:
            kind = "factors"
        else:
            kind = "events"
        rows.append(
            {
                "candidate": cid,
                "name": (new or old)["name"],
                "aliases": sorted({a for c in (old, new) if c for a in c.get("aliases", [])}),
                "kind": kind,
                "before": before,
                "after": after,
                "delta": delta,
                "factors": factors,
                "events": events,
            }
        )
    order = (
        "action",
        "release",
        "priority",
        "eligibility",
        "added",
        "removed",
        "factors",
        "events",
    )
    return sorted(
        rows,
        key=lambda row: (order.index(row["kind"]), -abs(row["delta"] or 0), row["candidate"]),
    )


def event_from_dict(d: dict) -> Event:
    d = dict(d)
    d["source"] = Source(**d["source"])
    return Event(**d)


def as_dict(obj) -> dict:
    return asdict(obj)
