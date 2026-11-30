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
SNAP_RE = re.compile(r"^radar_\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}(_r\d{1,3})?\.json$")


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


def _decisive_event(c: dict, s: dict | None) -> dict | None:
    """Решающее событие карточки: самое значимое событие кандидата внутри периода."""
    if not s:
        return None
    period = s.get("period") or {}
    lo, hi = period.get("from", ""), period.get("to", "9999")
    evs = [s["events"][i] for i in c["event_ids"] if i in s["events"]]
    inside = [e for e in evs if lo <= (e.get("event_date") or "")[:10] <= hi] or evs
    if not inside:
        return None
    e = min(inside, key=lambda e: (EVENT_RANK.get(e["type"], 9), e["id"]))
    d = e["details"]
    return {
        "type": e["type"],
        "label": EVENT_TYPES.get(e["type"], e["type"]),
        "title": e["title"],
        "date": e.get("event_date"),
        "url": e["source"]["url"],
        "record_id": e["source"]["record_id"],
        "why_stopped": d.get("why_stopped"),
        "date_basis": d.get("date_basis"),
    }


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


@router.get("/snapshots")
def list_snapshots():
    out = []
    for path in sorted(snap_dir().glob("radar_*.json")):
        if not SNAP_RE.match(path.name):
            continue
        s = _snapshot(path.name)
        out.append(
            {
                "id": path.name,
                "label": s["label"],
                "period": s["period"],
                "run_at": s["run_at"],
                "counts": s["counts"],
                "version": s.get("version", "r1"),
                "mode": (s.get("mode") or {}).get("kind", "retrospective"),
                "previous": s.get("previous"),
                "has_changes": bool(s.get("changes")),
                "method": (s.get("method") or {}).get("version"),
            }
        )
    return out


@router.get("/snapshots/{name}")
def get_release(name: str, limit: int = Query(50, ge=1, le=500)):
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
    by_decision: dict[str, int] = {}
    for e in s["events"].values():
        by_type[e["type"]] = by_type.get(e["type"], 0) + 1
        for c in e["countries"] or ["—"]:
            by_country[c] = by_country.get(c, 0) + 1
        if e["type"] in ("approval", "new_indication", "submission", "rejection"):
            juris = "FDA (США)" if e["source"]["name"] == "openfda" else e["source"]["name"]
            by_decision[juris] = by_decision.get(juris, 0) + 1
    counts = dict(s["counts"])
    counts.setdefault("novel_signal", sum(1 for c in s["candidates"].values() if c["novel"]))
    review = s.get("manual_review", [])
    return {
        "id": name,
        "label": s["label"],
        "period": s["period"],
        "run_at": s["run_at"],
        "version": s.get("version", "r1"),
        "mode": s.get("mode"),
        "method": s.get("method"),
        "previous": s.get("previous"),
        "sources": s["sources"],
        "counts": counts,
        "events_by_type": by_type,
        # страны площадок исследований (CT.gov) и юрисдикции решений регуляторов — раздельно
        "events_by_country": by_country,
        "events_by_site_country": by_country,
        "decisions_by_jurisdiction": by_decision,
        "release": [_brief(s["candidates"][c], s) for c in s["release"]],
        "watchlist": watch,
        "ranking": [_brief(c) for c in ranked[:limit]],
        "changes": s.get("changes"),
        "manual_review": review[:50],
        "manual_review_total": len(review),
    }


@router.get("/snapshots/{name}/candidates")
def list_candidates(
    name: str,
    q: str | None = None,
    action: str | None = None,
    modality: str | None = None,
    area: str | None = None,
    country: str | None = None,
    novel_only: bool = True,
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
    items.sort(key=lambda c: (-c["score"]["priority"], c["id"]))
    page = items[offset : offset + limit]
    return {
        "total": len(items),
        "offset": offset,
        "returned": len(page),
        "sort": "priority desc, id asc",
        "items": [_brief(c) for c in page],
    }


@router.get("/snapshots/{name}/events")
def get_events(
    name: str,
    type: str | None = None,
    country: str | None = None,
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=2000),
):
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
    return doc


@router.get("/snapshots/{name}/diff/{previous}")
def get_diff(
    name: str, previous: str, offset: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=5000)
):
    d = snapshot.diff(_snapshot(previous), _snapshot(name))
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


@router.post("/snapshots/{name}/candidates/{candidate_id}/recalc")
def recalc_candidate(name: str, candidate_id: str, req: RecalcRequest):
    """Расчёт по собственному профилю кандидата. Без профиля — «недостаточно данных» и
    список вводов; учебный пример BMS-986365 открывается только при mode=training."""
    s = _snapshot(name)
    if candidate_id not in s["candidates"]:
        raise HTTPException(404, "Кандидат не найден в срезе")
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
    return {**res, "snapshot": name}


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
    if req.date_to > date.today():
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
