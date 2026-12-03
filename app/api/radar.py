"""HTTP API радара: срезы, выпуск, кандидаты, события, досье, справочники кейса,
калькуляторы (рынок РФ, фармакоэкономика, сделка), пересчёт вывода и запуск нового среза
за период, который выбирает эксперт.

Работает на файлах срезов (snapshots/*.json) без БД: результат воспроизводим и проверяем.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import traceback
import uuid
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.radar import (
    card,
    case_reference,
    dossier,
    market,
    pharmacoecon,
    recalc,
    rf_scenarios,
    scoring,
    snapshot,
    watch,
    xlsx,
)
from app.radar import scale as scale_mod
from app.radar.models import EVENT_TYPES

router = APIRouter(prefix="/api/v1/radar", tags=["radar"])
SNAP_RE = re.compile(r"^radar_\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}(_r\d{1,3})?\.json$")


def snap_dir() -> Path:
    return snapshot.DEFAULT_OUT


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> dict:
    data = Path(path).read_bytes()
    result = json.loads(data)
    result["_file_sha256"] = hashlib.sha256(data).hexdigest()
    return result


def prewarm(n: int = 2) -> None:
    """Разобрать самые свежие срезы заранее, чтобы первый посетитель не ждал разбор JSON."""
    files = sorted(snap_dir().glob("radar_*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    try:
        list_snapshots()  # сводка всех срезов для списка вверху страницы
    except Exception:
        pass
    for f in files[:n]:
        try:
            _load(str(f), f.stat().st_mtime)
        except Exception:  # повреждённый файл покажет сам маршрут, прогрев не должен падать
            pass


def _snapshot(name: str) -> dict:
    if not SNAP_RE.match(name):
        raise HTTPException(404, "Срез не найден")
    path = snap_dir() / name
    if not path.exists():
        raise HTTPException(404, "Срез не найден")
    return _load(str(path), path.stat().st_mtime)


EVENT_RANK = {
    "approval": 0,
    "trial_stopped": 1,
    "results_posted": 2,
    "new_indication": 3,
    "rejection": 4,
    "submission": 5,
    "primary_completion": 6,
    "enrollment_started": 7,
    "trial_registered": 8,
}
REGULATORY_TYPES = {"approval", "new_indication", "submission", "rejection"}
TRIAL_SOURCES = {"ctgov", "manual:jrct", "manual:jprn", "manual:cde", "manual:chictr"}
NATIONAL_SOURCES = (
    ("JP", "trial", "jRCT / JPRN", {"manual:jrct", "manual:jprn"}),
    ("JP", "decision", "PMDA / MHLW", {"manual:pmda", "manual:mhlw"}),
    ("CN", "trial", "CDE / ChiCTR", {"manual:cde", "manual:chictr"}),
    ("CN", "decision", "NMPA", {"manual:nmpa"}),
)


def _study_event(event: dict) -> bool:
    return (
        event["type"] not in REGULATORY_TYPES and event["source"]["name"].lower() in TRIAL_SOURCES
    )


def _decision_authority(event: dict) -> str:
    source = event["source"]["name"]
    if source == "openfda":
        return "FDA (США)"
    details = event.get("details", {})
    authority = details.get("authority") or source.removeprefix("manual:")
    country = details.get("decision_country")
    return f"{authority} ({country})" if country else authority


def _evidence_quote(event: dict) -> str | None:
    details = event.get("details", {})
    return details.get("why_stopped") or details.get("evidence_quote")


def _decisive_event(c: dict, s: dict | None) -> dict | None:
    """Решающее событие карточки: самое значимое событие кандидата внутри периода."""
    if not s:
        return None
    period = s.get("period") or {}
    lo, hi = period.get("from", ""), period.get("to", "9999")
    evs = [s["events"][i] for i in c["event_ids"] if i in s["events"]]
    if not evs:
        return None
    inside = [
        e
        for e in evs
        if lo <= (e.get("event_date") or e["source"].get("published_at") or "")[:10] <= hi
    ]
    e = min(inside or evs, key=lambda e: (EVENT_RANK.get(e["type"], 9), e["id"]))
    d, source = e.get("details", {}), e["source"]
    expected = {
        "start_date": d.get("start_date") if d.get("start_date_type") == "ESTIMATED" else None,
        "primary_completion": (
            d.get("primary_completion") if d.get("primary_completion_type") == "ESTIMATED" else None
        ),
    }
    program_signals = (s.get("rf_context") or {}).get(c["id"], {}).get("external_signals", [])
    return {
        "type": e["type"],
        "label": EVENT_TYPES.get(e["type"], e["type"]),
        "title": e["title"],
        "date": e.get("event_date"),
        "url": source["url"],
        "record_id": source["record_id"],
        "source": source["name"],
        "published_at": source.get("published_at"),
        "fetched_at": source.get("fetched_at"),
        "quote": _evidence_quote(e),
        "in_period": bool(inside),
        "expected": {k: v for k, v in expected.items() if v},
        "program_signals": [
            {k: item.get(k) for k in ("source", "date", "url", "quote", "summary", "status")}
            for item in program_signals
            if e["type"] == "trial_stopped" and item.get("scope") == "program"
        ],
        "why_stopped": d.get("why_stopped"),
        "date_basis": d.get("date_basis"),
    }


def _coverage(s: dict, by_site: dict, by_decision: dict) -> list[dict]:
    sources = s["sources"]
    rows = []
    for key, country, scope, label, count in (
        ("ctgov", "US", "trial", "ClinicalTrials.gov", by_site.get("US", 0)),
        ("ctgov", "JP", "trial", "ClinicalTrials.gov", by_site.get("JP", 0)),
        ("ctgov", "CN", "trial", "ClinicalTrials.gov", by_site.get("CN", 0)),
        ("openfda", "US", "decision", "openFDA / Drugs@FDA", by_decision.get("FDA (США)", 0)),
    ):
        src = sources.get(key) or {}
        status = src.get("status", "checked" if src else "not_checked")
        if src.get("partial"):
            status = "partial"
        if src.get("error"):
            status = "error"
        rows.append(
            {
                "source": label,
                "country": country,
                "scope": scope,
                "status": status,
                "events": count if status == "checked" or count else None,
                "filter": {"source": key, "scope": scope, "country": country},
            }
        )
    manual = sources.get("manual") or {}
    for country, scope, label, names in NATIONAL_SOURCES:
        matches = [
            e
            for e in s["events"].values()
            if e["source"]["name"].lower() in names
            and country in e["countries"]
            and (e["type"] in REGULATORY_TYPES) == (scope == "decision")
        ]
        status = "has_events" if matches else "error" if manual.get("error") else "not_checked"
        rows.append(
            {
                "source": label,
                "country": country,
                "scope": scope,
                "status": status,
                "events": len(matches) if matches else None,
                "filter": {"source": ",".join(sorted(names)), "scope": scope, "country": country},
            }
        )
    return rows


def _brief(c: dict, s: dict | None = None) -> dict:
    sc = c["score"]
    q = sc.get("scale") or {}
    cons = sc.get("constraints") or []
    return {
        "id": c["id"],
        "name": c["name"],
        "aliases": c["aliases"][:6],
        "modality": c["modality"],
        "areas": c["areas"],
        "max_phase": c["max_phase"],
        "countries": c["countries"],
        "sponsors": c["sponsors"][:3],
        "conditions": c.get("conditions", [])[:3],
        "priority": sc["priority"],
        "score": sc["score"],
        "coverage": sc["coverage"],
        "action": sc["action"],
        "main_reason": sc["main_reason"],
        "auto_action": sc.get("auto_action"),
        "action_source": sc.get("action_source"),
        "status": sc.get("status"),
        "next_action": sc.get("next_action"),
        "route_limits": [x for x in cons if x["kind"] == "stop"],
        "checks": [x for x in cons if x["kind"] == "check"],
        "stop_factors": sc["stop_factors"],
        "n_events": len(c["event_ids"]),
        "flags": c.get("flags", []),
        "event": _decisive_event(c, s),
        "queue": {
            k: q.get(k)
            for k in ("s_min", "s_max", "coverage_pct", "informative_pct", "action", "admission")
        },
    }


def _eligible(c: dict) -> bool:
    if "eligible" in c:
        return bool(c["eligible"])
    return c["novel"] and not c["known_approved_us"]


# ---------- Срезы и выпуск ----------


# Сводка среза по (имени, времени изменения): список срезов не разбирает все файлы заново.
_META: dict[tuple[str, float], dict] = {}


@router.get("/snapshots")
def list_snapshots():
    out = []
    for path in sorted(snap_dir().glob("radar_*.json")):
        if not SNAP_RE.match(path.name):
            continue
        key = (str(path), path.stat().st_mtime)
        if key in _META:
            out.append(_META[key])
            continue
        s = _snapshot(path.name)
        _META[key] = item = (
            {
                "id": path.name,
                "label": s["label"],
                "period": s["period"],
                "run_at": s["run_at"],
                "counts": s["counts"],
                "version": s.get("version", "r1"),
                "mode": (s.get("mode") or {}).get("kind", "retrospective"),
                "previous": s.get("previous"),
                "derived_from": s.get("derived_from"),
                "has_changes": bool(s.get("changes")),
                "method": (s.get("method") or {}).get("version"),
                "sha256": s.get("_file_sha256"),
            }
        )
        out.append(item)
    return out


@router.get("/snapshots/{name}")
def get_release(
    name: str,
    limit: int = Query(50, ge=1, le=500),
    full: bool = Query(False, description="включить список изменений, полный рейтинг и пары"),
):
    s = _snapshot(name)
    ranked = sorted(
        (c for c in s["candidates"].values() if _eligible(c)),
        key=lambda c: (-c["score"]["priority"], c["id"]),
    )
    watch = {
        k: _brief(s["candidates"][cid], s)
        for k, cid in (s.get("watchlist") or {}).items()
        if cid in s["candidates"]
    }
    by_type: dict[str, int] = {}
    by_country: dict[str, int] = {}
    by_site: dict[str, int] = {}
    by_ct_site: dict[str, int] = {}
    by_decision: dict[str, int] = {}
    for e in s["events"].values():
        by_type[e["type"]] = by_type.get(e["type"], 0) + 1
        for c in e["countries"] or ["—"]:
            by_country[c] = by_country.get(c, 0) + 1
            if _study_event(e):
                by_site[c] = by_site.get(c, 0) + 1
                if e["source"]["name"] == "ctgov":
                    by_ct_site[c] = by_ct_site.get(c, 0) + 1
        if e["type"] in REGULATORY_TYPES:
            juris = _decision_authority(e)
            by_decision[juris] = by_decision.get(juris, 0) + 1
    counts = dict(s["counts"])
    counts.setdefault("novel_signal", sum(1 for c in s["candidates"].values() if c["novel"]))
    review = s.get("manual_review", [])
    return {
        "id": name,
        "label": s["label"],
        "period": s["period"],
        "run_at": s["run_at"],
        "sha256": s.get("_file_sha256"),
        "version": s.get("version", "r1"),
        "mode": s.get("mode"),
        "method": s.get("method"),
        "previous": s.get("previous"),
        "derived_from": s.get("derived_from"),
        "sources": s["sources"],
        "counts": counts,
        "events_by_type": by_type,
        # страны площадок исследований (CT.gov) и юрисдикции решений регуляторов — раздельно
        "events_by_country": by_country,
        "events_by_site_country": by_site,
        "decisions_by_jurisdiction": by_decision,
        "coverage": _coverage(s, by_ct_site, by_decision),
        "release": [_brief(s["candidates"][c], s) for c in s["release"]],
        "watchlist": watch,
        # Список изменений и рейтинг весят 90% ответа, страница выпуска их не показывает:
        # они приходят только по запросу full=1 (сравнение версий и выгрузка API).
        "ranking": [_brief(c) for c in ranked[:limit]] if full else [],
        "changes": s.get("changes") if full else None,
        "manual_review": review[:50] if full else [],
        "manual_review_total": len(review),
    }


POTENTIAL_CEILING = 80


@router.get("/snapshots/{name}/candidates")
def list_candidates(
    name: str,
    q: str | None = None,
    action: str | None = None,
    modality: str | None = None,
    area: str | None = None,
    country: str | None = None,
    novel_only: bool = True,
    sort: str = Query("priority", pattern="^(priority|potential)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
):
    s = _snapshot(name)
    ql = (q or "").strip().lower()
    items = []
    for c in s["candidates"].values():
        if novel_only and not _eligible(c):
            continue
        if action and c["score"]["action"] != action:
            continue
        if modality and c["modality"] != modality:
            continue
        if area and area not in c["areas"]:
            continue
        if country and country not in c["countries"]:
            continue
        if ql and not any(
            ql in a.lower()
            for a in [c["id"], c["name"], *c["aliases"], *c["sponsors"], *c["conditions"]]
        ):
            continue
        items.append(c)
    if sort == "potential":
        # Высокий потолок при большом пробеле в данных: кого стоит дособрать первым.
        def scale(c):
            return c["score"].get("scale") or {}

        # Потолок 80 и выше, в выпуск пока не попали: данные могут поднять их в начало.
        released = set(s.get("release") or [])
        items = [
            c
            for c in items
            if (scale(c).get("s_max") or 0) >= POTENTIAL_CEILING
            and c["id"] not in released
            and c["score"]["priority"] > 0
        ]
        items.sort(key=lambda c: (-scale(c).get("s_max", 0), -c["score"]["priority"], c["id"]))
    else:
        items.sort(key=lambda c: (-c["score"]["priority"], c["id"]))
    page = items[offset : offset + limit]
    return {
        "total": len(items),
        "offset": offset,
        "returned": len(page),
        "sort": "potential desc" if sort == "potential" else "priority desc, id asc",
        "items": [_brief(c, s) for c in page],
    }


@router.get("/snapshots/{name}/events")
def get_events(
    name: str,
    type: str | None = None,
    country: str | None = None,
    source: str | None = None,
    scope: str | None = Query(None, pattern="^(trial|decision)$"),
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=2000),
):
    s = _snapshot(name)
    ql = (q or "").lower()
    names = set(source.lower().split(",")) if source else None
    evs = []
    for e in s["events"].values():
        if names and e["source"]["name"].lower() not in names:
            continue
        if scope == "trial" and not _study_event(e):
            continue
        if scope == "decision" and e["type"] not in REGULATORY_TYPES:
            continue
        if type and e["type"] != type:
            continue
        if country and country not in e["countries"]:
            continue
        d = e.get("event_date") or ""
        if (date_from and d < date_from) or (date_to and d > date_to):
            continue
        if ql and ql not in (e["title"] + " " + " ".join(e["interventions"])).lower():
            continue
        evs.append(e)
    evs.sort(key=lambda e: (e.get("event_date") or "", e["id"]), reverse=True)
    page = evs[offset : offset + limit]
    return {
        "total": len(evs),
        "offset": offset,
        "returned": len(page),
        "sort": "event_date desc, id desc",
        "types": EVENT_TYPES,
        "items": page,
    }


@router.get("/snapshots/{name}/candidates/{candidate_id}/dossier")
def get_dossier(name: str, candidate_id: str, format: str = "json"):
    s = _snapshot(name)
    if candidate_id not in s["candidates"]:
        raise HTTPException(404, "Кандидат не найден в срезе")
    doc = dossier.build(s, candidate_id, snapshot.load_rf_context())
    if format == "md":
        stem = name.removesuffix(".json")
        return {
            "markdown": dossier.to_markdown(doc),
            "filename": f"dossier_{candidate_id}_{stem}.md",
        }
    model = rf_scenarios.attached_model(s, candidate_id)
    if model:
        doc["rf_scenario"] = model["model"]
    doc["card"] = card.build(doc, model)
    if format == "card":
        body = xlsx.card_workbook(doc["card"])
        fname = f"card_{candidate_id}.xlsx"
        return Response(
            body,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return doc


@router.get("/snapshots/{name}/diff/{previous}")
def get_diff(
    name: str,
    previous: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=5000),
    full: bool = False,
    q: str | None = None,
    candidate: str | None = None,
):
    before, after = _snapshot(previous), _snapshot(name)
    if full:
        changes = snapshot.compare_versions(before, after) if name != previous else []
        query = (q or "").strip().casefold()
        selected = next((c for c in changes if c["candidate"] == candidate), None)
        matching = [
            c
            for c in changes
            if not query
            or any(
                query in value.casefold() for value in (c["candidate"], c["name"], *c["aliases"])
            )
        ]
        return {
            "before": {"id": previous, "method": before.get("method")},
            "after": {"id": name, "method": after.get("method")},
            "total": len(matching),
            "offset": offset,
            "selected": selected,
            "candidates": matching[offset : offset + limit],
        }
    d = snapshot.diff(before, after)
    d["offset"], d["candidates"] = offset, d["candidates"][offset : offset + limit]
    d["returned"] = len(d["candidates"])
    return d


@router.get("/snapshots/{name}/review")
def get_review(name: str, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=1000)):
    """Очередь ручного разрешения склейки: все пары, конфликты первыми (R01)."""
    items = _snapshot(name).get("manual_review", [])
    return {"total": len(items), "offset": offset, "items": items[offset : offset + limit]}


# ---------- Справочники ----------


@router.get("/case/reference")
def case_ref():
    return case_reference.case_data()


@router.get("/team")
def team():
    tm = case_reference.team_master()
    return {
        k: tm.get(k)
        for k in (
            "source",
            "acceptance",
            "cusdev",
            "center_requests",
            "demand_inputs_bms",
            "comparator_packs",
            "deal_threshold",
        )
    }


@router.get("/methodology")
def methodology():
    return {
        "weights": scale_mod.DEFAULT_WEIGHTS,
        "labels": scale_mod.DOMAIN_LABELS,
        "thresholds": [scale_mod.LOW_THRESHOLD, scale_mod.HIGH_THRESHOLD],
        "money_scale_mrub": [scale_mod.MONEY_LOW_MRUB, scale_mod.MONEY_HIGH_MRUB],
        "queue_actions": scale_mod.QUEUE_ACTIONS,
        "event_types": EVENT_TYPES,
        "license_scenarios": pharmacoecon.LICENSE_SCENARIOS,
        "market_scenarios": market.SCENARIOS,
    }


# ---------- Калькуляторы ----------


class MarketRequest(BaseModel):
    params: dict
    years: int = Field(5, ge=1, le=15)


@router.post("/market")
def recalc_market(req: MarketRequest):
    try:
        params = market.from_dict(req.params)
    except TypeError as exc:
        raise HTTPException(422, f"Неверные параметры модели: {exc}") from exc
    return {"params": params.to_dict(), "scenarios": market.scenarios(params, req.years)}


class ScaleRequest(BaseModel):
    scores: dict
    weights: dict | None = None


@router.post("/scale")
def calc_scale(req: ScaleRequest):
    try:
        return scale_mod.evaluate(req.scores, req.weights).to_dict()
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


class DemandRequest(BaseModel):
    inputs: dict


@router.post("/demand")
def calc_demand(req: DemandRequest):
    allowed = pharmacoecon.DemandInputs.__dataclass_fields__
    try:
        inp = pharmacoecon.DemandInputs(**{k: v for k, v in req.inputs.items() if k in allowed})
        if not 1 <= inp.horizon_years <= 15:
            raise ValueError("Горизонт 1–15 лет")
        return pharmacoecon.demand(inp)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


class PharmacoRequest(BaseModel):
    kind: str
    args: dict


@router.post("/pharmacoecon")
def calc_pharmacoecon(req: PharmacoRequest):
    a = req.args
    try:
        if req.kind == "funnel":
            return pharmacoecon.funnel(
                float(a["base"]), [(s["label"], s.get("share")) for s in a["steps"]]
            )
        if req.kind == "icer":
            out = pharmacoecon.icer(a["cost_new"], a["effect_new"], a["cost_ref"], a["effect_ref"])
            out["cer_new"] = pharmacoecon.cer(a["cost_new"], a["effect_new"])
            out["cer_ref"] = pharmacoecon.cer(a["cost_ref"], a["effect_ref"])
            return out
        if req.kind == "qaly":
            return {
                "qaly": pharmacoecon.qaly(
                    a["pf_years"], a["pp_years"], a["u_pf"], a["u_pp"], a.get("ae_loss", 0.0)
                )
            }
        if req.kind == "cycles":
            return {"patient_cycles": pharmacoecon.patient_cycles(a["starts"], a["continuation"])}
        if req.kind == "budget":
            return pharmacoecon.budget_impact(
                a["eligible"], a["switch_share"], a["extra_cost_per_patient"]
            )
        if req.kind == "cagr":
            return {"cagr": pharmacoecon.cagr(a["n_start"], a["n_end"], a["years"])}
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(422, f"Неверные аргументы: {exc}") from exc
    raise HTTPException(404, f"Неизвестный расчёт: {req.kind}")


class DealOverrides(BaseModel):
    """Допущения сделки. Неизвестное поле или значение вне диапазона → 422 с именем поля."""

    model_config = {"extra": "forbid"}
    annual_new_entries: float | None = Field(None, ge=0, le=1_000_000)
    access_share: float | None = Field(None, ge=0, le=1)
    uptake_share: float | None = Field(None, ge=0, le=1)
    months_on_therapy: int | None = Field(None, ge=1, le=120)
    launch_year: int | None = Field(None, ge=2020, le=2060)
    net_price_rub: float | None = Field(None, ge=0, le=100_000_000)
    variable_cost_rub: float | None = Field(None, ge=0, le=100_000_000)
    royalty_share: float | None = Field(None, ge=0, le=1)
    fixed_cost_mrub_per_year: float | None = Field(None, ge=0, le=100_000)
    preparation_mrub: float | None = Field(None, ge=0, le=100_000)
    upfront_mrub: float | None = Field(None, ge=0, le=100_000)
    discount_rate: float | None = Field(None, gt=-1, le=1)


class DealRequest(BaseModel):
    scenario: str = Field("base", pattern="^(low|base|high)$")
    overrides: DealOverrides = Field(default_factory=DealOverrides)


@router.post("/deal")
def calc_deal(req: DealRequest):
    """Общий метод сделки — только учебный сценарий BMS-986365, ответ подписан."""
    try:
        res = pharmacoecon.license_deal(
            pharmacoecon.license_params(req.scenario, **req.overrides.model_dump(exclude_none=True))
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if not res.get("ok"):
        raise HTTPException(422, "; ".join(res.get("errors", [])))
    return {**res, "label": recalc.TRAINING_LABEL, "profile": recalc.TRAINING_PROFILE}


class RecalcRequest(BaseModel):
    scenario: str = Field("base", pattern="^(low|base|high)$")
    overrides: DealOverrides = Field(default_factory=DealOverrides)
    mode: str = Field("own", pattern="^(own|training)$")
    model_version: str | None = Field(None, max_length=80)


@router.post("/snapshots/{name}/candidates/{candidate_id}/recalc")
def recalc_candidate(name: str, candidate_id: str, req: RecalcRequest):
    """Расчёт по собственному профилю кандидата. Без профиля — «недостаточно данных» и
    список вводов; учебный пример BMS-986365 открывается только при mode=training."""
    s = _snapshot(name)
    if candidate_id not in s["candidates"]:
        raise HTTPException(404, "Кандидат не найден в срезе")
    attached = rf_scenarios.attached_model(s, candidate_id)
    if req.model_version is not None:
        if req.mode != "own" or req.overrides.model_dump(exclude_none=True):
            raise HTTPException(422, "Введите параметры допущений в расчёте спроса")
        if not attached or req.model_version != attached["model"]["id"]:
            raise HTTPException(404, "Расчётный сценарий не найден для этого кандидата и среза")
        metadata = attached["model"]
        profiles = rf_scenarios.demand_profiles(attached)
        return {
            "status": "ready",
            "candidate": candidate_id,
            "name": s["candidates"][candidate_id]["name"],
            "snapshot": name,
            "parameter_basis": "separate_model",
            "cohort": metadata["cohort"],
            "model": metadata,
            "demand_profile": profiles["base"],
            "demand_scenarios": profiles,
        }
    pinned = s.get("rf_context")
    if pinned is not None:
        ctx = pinned.get(candidate_id) or {}
    else:
        ctx = (
            case_reference.resolve_context(s["candidates"], snapshot.load_rf_context()).get(
                candidate_id
            )
            or {}
        )
    try:
        res = recalc.for_candidate(
            s["candidates"][candidate_id],
            ctx,
            req.scenario,
            req.overrides.model_dump(exclude_none=True),
            req.mode,
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if res["status"] == "ready" and not res["after"]["deal"].get("ok"):
        raise HTTPException(422, "; ".join(res["after"]["deal"].get("errors", [])))
    parameter_basis = "snapshot" if pinned is not None else "current_reference"
    return {
        **res,
        "snapshot": name,
        "parameter_basis": parameter_basis,
        **({"available_models": [attached["model"]]} if attached else {}),
    }


# ---------- Запуск нового среза (период выбирает эксперт) ----------

JOBS: dict[str, dict] = {}
_JOB_LOCK = threading.Lock()


def _jobs_file() -> Path:
    return snapshot.DEFAULT_OUT.parent / "data" / "runs.json"


def _save_jobs() -> None:
    """Журнал запусков переживает перезапуск сервиса (R11)."""
    path = _jobs_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(list(JOBS.values())[-50:], ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_jobs() -> None:
    """При старте: задачи со статусом «выполняется» — прерваны перезапуском."""
    path = _jobs_file()
    if not path.exists() or JOBS:
        return
    try:
        for j in json.loads(path.read_text(encoding="utf-8")):
            if j.get("status") == "running":
                j.update(
                    status="interrupted",
                    error="Сервис перезапущен во время сборки. Готовые срезы не повреждены.",
                )
            JOBS[j["id"]] = j
    except (OSError, ValueError, KeyError):
        pass


class RunRequest(BaseModel):
    date_from: date
    date_to: date
    label: str | None = None
    previous: str | None = None
    max_pages: int | None = Field(None, ge=1, le=200)
    # fetch — обновить из источников; replay — повтор по сохранённым ответам (W06)
    mode: str = Field("fetch", pattern="^(fetch|replay)$")
    # True — «что было публично известно на дату окончания» (R07)
    as_known: bool = False


def _run_job(job_id: str, req: RunRequest):
    job = JOBS[job_id]

    def log(msg):
        job["log"].append(f"{datetime.now().strftime('%H:%M:%S')} {msg}")

    try:
        prev = snap_dir() / req.previous if req.previous else None
        path = snapshot.run(
            req.date_from,
            req.date_to,
            out_dir=snap_dir(),
            cache=snapshot.DEFAULT_CACHE,
            max_pages=req.max_pages,
            label=req.label,
            previous=prev,
            log=log,
            offline=req.mode == "replay",
            as_known=req.as_known,
        )
        snap = json.loads(path.read_text(encoding="utf-8"))
        src = snap.get("sources", {})
        problems = [
            k
            for k, v in src.items()
            if isinstance(v, dict) and (v.get("error") or v.get("partial"))
        ]
        job.update(
            status="partial" if problems else "done",
            snapshot=path.name,
            partial_sources=problems,
            finished_at=datetime.now().isoformat(timespec="seconds"),
        )
    except Exception as exc:  # видно в интерфейсе, сервер не падает
        job.update(
            status="error",
            error=f"{type(exc).__name__}: {exc}",
            finished_at=datetime.now().isoformat(timespec="seconds"),
        )
        job["log"].append(traceback.format_exc(limit=3))
    finally:
        _save_jobs()


@router.post("/runs", status_code=202)
def start_run(req: RunRequest):
    if req.date_to < req.date_from:
        raise HTTPException(422, "Конец периода раньше начала")
    if (req.date_to - req.date_from).days + 1 > 400:
        raise HTTPException(422, "Период не длиннее 400 календарных дней (обе даты включаются)")
    # Сутки запаса на часовой пояс: у пользователя в Москве «сегодня» наступает раньше, чем по UTC.
    if req.date_to > date.today() + timedelta(days=1):
        raise HTTPException(422, "Конец периода в будущем")
    if req.previous:
        _snapshot(req.previous)
    load_jobs()
    with _JOB_LOCK:
        running = [j for j in JOBS.values() if j["status"] == "running"]
        if running:
            raise HTTPException(
                409,
                {
                    "message": "Уже идёт построение среза, дождитесь окончания",
                    "job_id": running[0]["id"],
                },
            )
        job_id = uuid.uuid4().hex[:12]
        JOBS[job_id] = {
            "id": job_id,
            "status": "running",
            "log": [],
            "request": json.loads(req.model_dump_json()),
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        _save_jobs()
    threading.Thread(target=_run_job, args=(job_id, req), daemon=True).start()
    return JOBS[job_id]


@router.get("/runs")
def list_runs():
    load_jobs()
    return sorted(JOBS.values(), key=lambda j: j["started_at"], reverse=True)


@router.get("/runs/{job_id}")
def get_run(job_id: str):
    load_jobs()
    if job_id not in JOBS:
        raise HTTPException(404, "Задача не найдена")
    return JOBS[job_id]


# ---------- Замечания эксперта (W07) ----------


class FeedbackRequest(BaseModel):
    model_config = {"extra": "forbid"}
    client_id: str = Field(..., min_length=8, max_length=64, pattern="^[A-Za-z0-9_-]+$")
    snapshot: str = Field(..., max_length=80)
    candidate: str | None = Field(None, max_length=120)
    event: str | None = Field(None, max_length=160)
    section: str = Field(..., max_length=60)
    kind: str = Field(..., pattern="^(role|merge|interpretation|other)$")
    comment: str = Field(..., min_length=3, max_length=4000)
    link: str | None = Field(None, max_length=500)


def _feedback_file() -> Path:
    return snapshot.DEFAULT_OUT.parent / "data" / "feedback.jsonl"


@router.post("/feedback", status_code=201)
def post_feedback(req: FeedbackRequest):
    """Принимает замечание и возвращает его ID. Повтор с тем же client_id не создаёт дубль."""
    if not SNAP_RE.match(req.snapshot):
        raise HTTPException(422, "snapshot: неизвестный срез")
    path = _feedback_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _JOB_LOCK:
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                if rec.get("client_id") == req.client_id:
                    return {"id": rec["id"], "status": "received", "duplicate": True}
        rec = {
            "id": "FB-" + uuid.uuid4().hex[:8].upper(),
            **req.model_dump(),
            "received_at": datetime.now().isoformat(timespec="seconds"),
        }
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"id": rec["id"], "status": "received", "duplicate": False}


# ---------- Подписки, оповещения, дайджест, патентное право ----------


def _latest_snapshot_name() -> str | None:
    """Самый свежий срез по тому же правилу, что и выбор по умолчанию на сайте."""
    items = list_snapshots()
    if not items:
        return None
    rev = lambda x: int((x.get("version") or "r1").lstrip("r") or 1)  # noqa: E731
    return max(items, key=lambda x: (x["period"]["to"], rev(x), x["run_at"]))["id"]


@router.get("/watch")
def get_watch():
    """Подписки команды с текущим приоритетом и последним оповещением по каждой."""
    subs = watch.subscriptions()
    name = _latest_snapshot_name()
    s = _snapshot(name) if name else None
    last: dict[str, dict] = {}
    for a in watch.alerts(500):
        last.setdefault(a["molecule_id"], a)
    out = []
    for sub in subs:
        c = (s or {}).get("candidates", {}).get(sub["id"])
        out.append(
            {**sub, "current": _brief(c, s) if c else None, "last_alert": last.get(sub["id"])}
        )
    return {"snapshot": name, "items": out}


@router.post("/watch/{candidate_id}")
def add_watch(candidate_id: str, name: str = Query("", max_length=200)):
    if not re.fullmatch(r"[\w.\-%+]{1,120}", candidate_id):
        raise HTTPException(422, "Неверный идентификатор кандидата")
    return {"items": watch.subscribe(candidate_id, name or candidate_id)}


@router.delete("/watch/{candidate_id}")
def remove_watch(candidate_id: str):
    return {"items": watch.unsubscribe(candidate_id)}


@router.get("/alerts")
def get_alerts(limit: int = Query(100, ge=1, le=1000), molecule: str | None = None):
    items = watch.alerts(2000)
    if molecule:
        items = [a for a in items if a["molecule_id"] == molecule]
    return {"items": items[:limit], "total": len(items)}


@router.get("/digest")
def get_digest():
    return watch.latest_digest() or {}


@router.get("/patent-law")
def get_patent_law(limit: int = Query(50, ge=1, le=500)):
    return {"items": watch.patent_law(limit)}


class Settings(BaseModel):
    phase_boost: dict[str, float]


@router.get("/settings")
def get_settings():
    prof = scoring.load_profile()
    return {"phase_boost": prof["phase_boost"], "defaults": scoring.DEFAULT_PHASE_BOOST}


@router.put("/settings")
def put_settings(body: Settings):
    allowed = set(scoring.DEFAULT_PHASE_BOOST)
    if set(body.phase_boost) - allowed:
        raise HTTPException(422, f"Надбавка задаётся только для {sorted(allowed)}")
    if any(not 0 <= v <= 0.3 for v in body.phase_boost.values()):
        raise HTTPException(422, "Надбавка от 0 до 0,3")
    cur = scoring.load_settings()
    cur["phase_boost"] = {k: round(v, 3) for k, v in body.phase_boost.items()}
    scoring.SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    scoring.SETTINGS_PATH.write_text(
        json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return get_settings()


def _rescore_job(job_id: str, name: str):
    job = JOBS[job_id]
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from rebuild_snapshots import rescore

        out = rescore(snap_dir() / name, None)
        job.update(
            status="done",
            snapshot=out.name,
            finished_at=datetime.now().isoformat(timespec="seconds"),
        )
    except Exception as exc:  # видно в журнале запусков
        job.update(
            status="error",
            error=f"{type(exc).__name__}: {exc}",
            finished_at=datetime.now().isoformat(timespec="seconds"),
        )
    finally:
        _save_jobs()


@router.post("/settings/apply", status_code=202)
def apply_settings():
    """Пересчитать самый свежий срез с текущими настройками модели (новая версия)."""
    load_jobs()
    name = _latest_snapshot_name()
    if not name:
        raise HTTPException(404, "Срезов нет")
    s = _snapshot(name)
    with _JOB_LOCK:
        if any(j["status"] == "running" for j in JOBS.values()):
            raise HTTPException(
                409, {"message": "Уже идёт пересчёт или сборка, дождитесь окончания"}
            )
        job_id = uuid.uuid4().hex[:12]
        JOBS[job_id] = {
            "id": job_id,
            "status": "running",
            "log": [],
            "request": {
                "date_from": s["period"]["from"],
                "date_to": s["period"]["to"],
                "mode": "rescore",
                "as_known": False,
            },
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        _save_jobs()
    threading.Thread(target=_rescore_job, args=(job_id, name), daemon=True).start()
    return JOBS[job_id]
