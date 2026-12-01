"""Версионные расчёты, которые можно открыть поверх архивного выпуска."""

import json
from functools import lru_cache
from math import prod
from pathlib import Path

MODEL_PATH = (
    Path(__file__).resolve().parents[2]
    / "radar_inputs"
    / "rf_scenarios"
    / "bomedemstat-pv-rf-v1.json"
)


@lru_cache(maxsize=1)
def _bomedemstat_model() -> dict:
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


def attached_model(snap: dict, candidate_id: str) -> dict | None:
    """Показывать модель, если кандидат и событие из её основания есть в выпуске."""
    if candidate_id != "bomedemstat" or candidate_id not in snap["release"]:
        return None
    data = _bomedemstat_model()
    anchor = data["anchor"]
    if anchor["event_id"] not in snap["candidates"][candidate_id]["event_ids"]:
        return None
    event = snap["events"].get(anchor["event_id"], {})
    if (
        event.get("event_date") != anchor["event_date"]
        or event.get("phase") != anchor["phase"]
        or event.get("source", {}).get("record_id") != data["model"]["anchor_trial"]
    ):
        return None
    return data


def demand_profiles(data: dict) -> dict:
    """Перевести допущения в параметры существующей помесячной модели."""
    diagnosed = data["registry"]["new_registrations"]
    profiles = {}
    for name, row in data["scenarios"].items():
        shares = row["funnel_shares"]
        params = dict(row["demand"])
        params["annual_new_entries"] = round(diagnosed * prod(shares.values()), 6)
        inputs = " × ".join(f"{v:.0%}" for v in shares.values())
        params["sources"] = {
            **data["sources"],
            "IN01": (
                f"{diagnosed} впервые взятых на учёт с D45 за 2025 год × {inputs} "
                f"= {params['annual_new_entries']:g} входа в линию в год. Доли — допущения. "
                "Формула приближает установившийся поток, а не переходы в год диагноза."
            ),
        }
        profiles[name] = params
    return profiles
