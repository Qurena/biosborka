"""HTTP API радара: срезы, выпуск, досье, пересчёт модели рынка РФ.

Работает на файлах срезов (snapshots/*.json) и не требует БД — так жюри может проверить
воспроизводимость, а фронт Альфа-Хака переиспользует тот же API-клиент.
"""

from __future__ import annotations

import json
from functools import lru_cache

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.radar import dossier, market, snapshot

router = APIRouter(prefix="/api/v1/radar", tags=["radar"])


@lru_cache(maxsize=8)
def _load(name: str, mtime: float) -> dict:
    return json.loads((snapshot.DEFAULT_OUT / name).read_text(encoding="utf-8"))


def _snapshot(name: str) -> dict:
    path = snapshot.DEFAULT_OUT / name
    if not name.endswith(".json") or path.parent != snapshot.DEFAULT_OUT or not path.exists():
        raise HTTPException(404, "Срез не найден")
    return _load(name, path.stat().st_mtime)


@router.get("/snapshots")
def list_snapshots():
    out = []
    for path in sorted(snapshot.DEFAULT_OUT.glob("radar_*.json")):
        s = _snapshot(path.name)
        out.append({"id": path.name, "label": s["label"], "period": s["period"],
                    "run_at": s["run_at"], "counts": s["counts"]})
    return out


@router.get("/snapshots/{name}")
def get_release(name: str, limit: int = 50):
    s = _snapshot(name)
    ranked = sorted(
        (c for c in s["candidates"].values() if c["novel"] and not c["known_approved_us"]),
        key=lambda c: (-c["score"]["priority"], c["id"]),
    )
    def brief(c):
        sc = c["score"]
        return {"id": c["id"], "name": c["name"], "aliases": c["aliases"][:6],
                "modality": c["modality"], "areas": c["areas"], "max_phase": c["max_phase"],
                "countries": c["countries"], "sponsors": c["sponsors"][:3],
                "priority": sc["priority"], "score": sc["score"], "coverage": sc["coverage"],
                "action": sc["action"], "main_reason": sc["main_reason"]}
    return {
        "label": s["label"], "period": s["period"], "run_at": s["run_at"],
        "sources": s["sources"], "counts": s["counts"],
        "release": [brief(s["candidates"][c]) for c in s["release"]],
        "ranking": [brief(c) for c in ranked[:limit]],
        "changes": s.get("changes"),
        "manual_review": s.get("manual_review", [])[:50],
    }


@router.get("/snapshots/{name}/events")
def get_events(name: str, type: str | None = None, limit: int = 200):
    s = _snapshot(name)
    evs = [e for e in s["events"].values() if type is None or e["type"] == type]
    evs.sort(key=lambda e: e.get("event_date") or "", reverse=True)
    return evs[:limit]


@router.get("/snapshots/{name}/candidates/{candidate_id}/dossier")
def get_dossier(name: str, candidate_id: str, format: str = "json"):
    s = _snapshot(name)
    if candidate_id not in s["candidates"]:
        raise HTTPException(404, "Кандидат не найден в срезе")
    doc = dossier.build(s, candidate_id, snapshot.load_rf_context())
    if format == "md":
        return {"markdown": dossier.to_markdown(doc)}
    return doc


class MarketRequest(BaseModel):
    params: dict
    years: int = 5


@router.post("/market")
def recalc_market(req: MarketRequest):
    try:
        params = market.from_dict(req.params)
    except TypeError as exc:
        raise HTTPException(422, f"Неверные параметры модели: {exc}") from exc
    return {"params": params.to_dict(), "scenarios": market.scenarios(params, req.years)}
