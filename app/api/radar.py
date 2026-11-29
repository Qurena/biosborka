"""HTTP API радара: срезы, выпуск, кандидаты, события, досье, справочники кейса,
калькуляторы (рынок РФ, фармакоэкономика, сделка), пересчёт вывода и запуск нового среза
за период, который выбирает эксперт.

Работает на файлах срезов (snapshots/*.json) без БД: результат воспроизводим и проверяем.
"""

from __future__ import annotations

import json
import re
import threading
import traceback
import uuid
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.radar import case_reference, dossier, market, pharmacoecon, recalc, snapshot
from app.radar import scale as scale_mod
from app.radar.models import EVENT_TYPES

router = APIRouter(prefix="/api/v1/radar", tags=["radar"])
SNAP_RE = re.compile(r"^radar_\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.json$")


def snap_dir() -> Path:
    return snapshot.DEFAULT_OUT


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _snapshot(name: str) -> dict:
    if not SNAP_RE.match(name):
        raise HTTPException(404, "Срез не найден")
    path = snap_dir() / name
    if not path.exists():
        raise HTTPException(404, "Срез не найден")
    return _load(str(path), path.stat().st_mtime)


def _brief(c: dict) -> dict:
    sc = c["score"]
    q = sc.get("scale") or {}
    return {"id": c["id"], "name": c["name"], "aliases": c["aliases"][:6],
            "modality": c["modality"], "areas": c["areas"], "max_phase": c["max_phase"],
            "countries": c["countries"], "sponsors": c["sponsors"][:3],
            "priority": sc["priority"], "score": sc["score"], "coverage": sc["coverage"],
            "action": sc["action"], "main_reason": sc["main_reason"],
            "stop_factors": sc["stop_factors"], "n_events": len(c["event_ids"]),
            "flags": c.get("flags", []),
            "queue": {k: q.get(k) for k in ("s_min", "s_max", "coverage_pct", "action",
                                            "admission")}}


def _eligible(c: dict) -> bool:
    return c["novel"] and not c["known_approved_us"]


# ---------- Срезы и выпуск ----------

@router.get("/snapshots")
def list_snapshots():
    out = []
    for path in sorted(snap_dir().glob("radar_*.json")):
        if not SNAP_RE.match(path.name):
            continue
        s = _snapshot(path.name)
        out.append({"id": path.name, "label": s["label"], "period": s["period"],
                    "run_at": s["run_at"], "counts": s["counts"]})
    return out


@router.get("/snapshots/{name}")
def get_release(name: str, limit: int = Query(50, ge=1, le=500)):
    s = _snapshot(name)
    ranked = sorted((c for c in s["candidates"].values() if _eligible(c)),
                    key=lambda c: (-c["score"]["priority"], c["id"]))
    watch = {k: _brief(s["candidates"][cid]) for k, cid in (s.get("watchlist") or {}).items()
             if cid in s["candidates"]}
    by_type: dict[str, int] = {}
    by_country: dict[str, int] = {}
    for e in s["events"].values():
        by_type[e["type"]] = by_type.get(e["type"], 0) + 1
        for c in e["countries"] or ["—"]:
            by_country[c] = by_country.get(c, 0) + 1
    return {
        "id": name, "label": s["label"], "period": s["period"], "run_at": s["run_at"],
        "sources": s["sources"], "counts": s["counts"],
        "events_by_type": by_type, "events_by_country": by_country,
        "release": [_brief(s["candidates"][c]) for c in s["release"]],
        "watchlist": watch,
        "ranking": [_brief(c) for c in ranked[:limit]],
        "changes": s.get("changes"),
        "manual_review": s.get("manual_review", [])[:50],
    }


@router.get("/snapshots/{name}/candidates")
def list_candidates(name: str, q: str | None = None, action: str | None = None,
                    modality: str | None = None, area: str | None = None,
                    country: str | None = None, novel_only: bool = True,
                    offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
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
        if ql and not any(ql in a.lower() for a in [c["id"], c["name"], *c["aliases"],
                                                     *c["sponsors"], *c["conditions"]]):
            continue
        items.append(c)
    items.sort(key=lambda c: (-c["score"]["priority"], c["id"]))
    return {"total": len(items), "items": [_brief(c) for c in items[offset:offset + limit]]}


@router.get("/snapshots/{name}/events")
def get_events(name: str, type: str | None = None, country: str | None = None,
               q: str | None = None, date_from: str | None = None, date_to: str | None = None,
               limit: int = Query(200, ge=1, le=2000)):
    s = _snapshot(name)
    ql = (q or "").lower()
    evs = []
    for e in s["events"].values():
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
    evs.sort(key=lambda e: e.get("event_date") or "", reverse=True)
    return {"total": len(evs), "types": EVENT_TYPES, "items": evs[:limit]}


@router.get("/snapshots/{name}/candidates/{candidate_id}/dossier")
def get_dossier(name: str, candidate_id: str, format: str = "json"):
    s = _snapshot(name)
    if candidate_id not in s["candidates"]:
        raise HTTPException(404, "Кандидат не найден в срезе")
    doc = dossier.build(s, candidate_id, snapshot.load_rf_context())
    if format == "md":
        return {"markdown": dossier.to_markdown(doc)}
    return doc


@router.get("/snapshots/{name}/diff/{previous}")
def get_diff(name: str, previous: str):
    return snapshot.diff(_snapshot(previous), _snapshot(name))


# ---------- Справочники ----------

@router.get("/case/reference")
def case_ref():
    return case_reference.case_data()


@router.get("/team")
def team():
    tm = case_reference.team_master()
    return {k: tm.get(k) for k in ("source", "acceptance", "cusdev", "center_requests",
                                   "demand_inputs_bms", "comparator_packs", "deal_threshold")}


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
            return pharmacoecon.funnel(float(a["base"]),
                                       [(s["label"], s.get("share")) for s in a["steps"]])
        if req.kind == "icer":
            out = pharmacoecon.icer(a["cost_new"], a["effect_new"], a["cost_ref"],
                                    a["effect_ref"])
            out["cer_new"] = pharmacoecon.cer(a["cost_new"], a["effect_new"])
            out["cer_ref"] = pharmacoecon.cer(a["cost_ref"], a["effect_ref"])
            return out
        if req.kind == "qaly":
            return {"qaly": pharmacoecon.qaly(a["pf_years"], a["pp_years"], a["u_pf"],
                                              a["u_pp"], a.get("ae_loss", 0.0))}
        if req.kind == "cycles":
            return {"patient_cycles": pharmacoecon.patient_cycles(a["starts"],
                                                                  a["continuation"])}
        if req.kind == "budget":
            return pharmacoecon.budget_impact(a["eligible"], a["switch_share"],
                                              a["extra_cost_per_patient"])
        if req.kind == "cagr":
            return {"cagr": pharmacoecon.cagr(a["n_start"], a["n_end"], a["years"])}
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(422, f"Неверные аргументы: {exc}") from exc
    raise HTTPException(404, f"Неизвестный расчёт: {req.kind}")


class DealRequest(BaseModel):
    scenario: str = "base"
    overrides: dict = Field(default_factory=dict)


@router.post("/deal")
def calc_deal(req: DealRequest):
    try:
        return pharmacoecon.license_deal(pharmacoecon.license_params(req.scenario,
                                                                     **req.overrides))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


class RecalcRequest(BaseModel):
    scenario: str = "base"
    overrides: dict = Field(default_factory=dict)


@router.post("/snapshots/{name}/candidates/{candidate_id}/recalc")
def recalc_candidate(name: str, candidate_id: str, req: RecalcRequest):
    s = _snapshot(name)
    if candidate_id not in s["candidates"]:
        raise HTTPException(404, "Кандидат не найден в срезе")
    ctx = case_reference.resolve_context(s["candidates"], snapshot.load_rf_context())
    base = (ctx.get(candidate_id) or {}).get("license") or {}
    try:
        return recalc.compare(s["candidates"][candidate_id], req.scenario, req.overrides,
                              {k: v for k, v in base.items() if k != "sources"})
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


# ---------- Запуск нового среза (период выбирает эксперт) ----------

JOBS: dict[str, dict] = {}
_JOB_LOCK = threading.Lock()


class RunRequest(BaseModel):
    date_from: date
    date_to: date
    label: str | None = None
    previous: str | None = None
    max_pages: int | None = Field(None, ge=1, le=200)


def _run_job(job_id: str, req: RunRequest):
    job = JOBS[job_id]

    def log(msg):
        job["log"].append(f"{datetime.now().strftime('%H:%M:%S')} {msg}")

    try:
        prev = snap_dir() / req.previous if req.previous else None
        path = snapshot.run(req.date_from, req.date_to, out_dir=snap_dir(),
                            cache=snapshot.DEFAULT_CACHE, max_pages=req.max_pages,
                            label=req.label, previous=prev, log=log)
        job.update(status="done", snapshot=path.name)
    except Exception as exc:  # видно в интерфейсе, сервер не падает
        job.update(status="error", error=f"{type(exc).__name__}: {exc}")
        job["log"].append(traceback.format_exc(limit=3))


@router.post("/runs", status_code=202)
def start_run(req: RunRequest):
    if req.date_to < req.date_from:
        raise HTTPException(422, "Конец периода раньше начала")
    if (req.date_to - req.date_from).days > 400:
        raise HTTPException(422, "Период не длиннее 400 дней")
    if req.date_to > date.today():
        raise HTTPException(422, "Конец периода в будущем")
    if req.previous:
        _snapshot(req.previous)
    with _JOB_LOCK:
        if any(j["status"] == "running" for j in JOBS.values()):
            raise HTTPException(409, "Уже идёт построение среза — дождитесь окончания")
        job_id = uuid.uuid4().hex[:12]
        JOBS[job_id] = {"id": job_id, "status": "running", "log": [],
                        "request": json.loads(req.model_dump_json()),
                        "started_at": datetime.now().isoformat(timespec="seconds")}
    threading.Thread(target=_run_job, args=(job_id, req), daemon=True).start()
    return JOBS[job_id]


@router.get("/runs")
def list_runs():
    return sorted(JOBS.values(), key=lambda j: j["started_at"], reverse=True)


@router.get("/runs/{job_id}")
def get_run(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "Задача не найдена")
    return JOBS[job_id]
