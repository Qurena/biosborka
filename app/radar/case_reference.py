"""Справочные данные кейса и ручная экспертиза команды, привязанные к кандидатам радара.

- Материалы организаторов (QR последнего слайда): 35 КИ по РПЖ, препараты, регистрация РФ,
  онкостатистика РФ 2024 — app/radar/reference/case_prostate/*.json.
- Рабочая книга команды (Андрей): досье BMS-986365 и MariTide, вводы спроса —
  radar_inputs/curated/team_master.json.
- Контекст РФ по кандидату (radar_inputs/rf_context.json) — ключ может быть id кандидата
  или любой его алиас (код, МНН): радар сам найдёт кандидата.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = Path(__file__).parent / "reference" / "case_prostate"
TEAM_MASTER = ROOT / "radar_inputs" / "curated" / "team_master.json"
WATCHLIST = ROOT / "radar_inputs" / "watchlist.json"

# Состояния болезни из дерева организаторов → ключевые слова в conditions/названиях КИ
DISEASE_STATES = {
    "mCRPC": ("metastatic castration-resistant", "mcrpc", "metastatic castration resistant",
              "мкррпж"),
    "nmCRPC": ("non-metastatic castration", "nmcrpc", "нмкррпж"),
    "mHSPC": ("hormone-sensitive", "hormone sensitive", "castration-sensitive", "mhspc",
              "mcspc", "мгчрпж"),
}
PROSTATE = ("prostate", "предстатель", "рпж")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9а-я]+", "", (s or "").lower())


@lru_cache(maxsize=1)
def case_data() -> dict:
    out = {}
    for name in ("trials", "drugs", "rf_registration", "criteria", "rf_2024", "meta"):
        p = CASE_DIR / f"{name}.json"
        out[name] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    return out


@lru_cache(maxsize=1)
def team_master() -> dict:
    if not TEAM_MASTER.exists():
        return {}
    return json.loads(TEAM_MASTER.read_text(encoding="utf-8"))


def load_watchlist() -> list[dict]:
    """Список отслеживаемых кандидатов: NCT-номера тянутся в каждый срез независимо от
    периода (события — только с датой ≤ конца периода)."""
    items = []
    if WATCHLIST.exists():
        items.extend(json.loads(WATCHLIST.read_text(encoding="utf-8")))
    for key, d in team_master().get("dossiers", {}).items():
        if not any(i.get("key") == key for i in items):
            items.append({"key": key, "aliases": d["aliases"], "nct_ids": d["tracked_nct"],
                          "why": d.get("action", "")})
    return items


def is_prostate(texts: list[str]) -> bool:
    t = " ".join(texts).lower()
    return any(k in t for k in PROSTATE)


def disease_states(texts: list[str]) -> list[str]:
    t = " ".join(texts).lower()
    return [s for s, keys in DISEASE_STATES.items() if any(k in t for k in keys)]


def comparators_for(conditions: list[str], titles: list[str] | None = None) -> dict | None:
    """Опорные КИ организаторов для той же болезни и состояния (кейс 3: конкуренты)."""
    texts = list(conditions) + list(titles or [])
    if not is_prostate(texts):
        return None
    states = disease_states(texts)
    trials = case_data()["trials"]
    picked = [t for t in trials if not states or any(s.lower() in t["disease_state"].lower()
                                                     for s in states)]
    return {
        "disease": "Рак предстательной железы",
        "states": states or ["состояние не определено по названию — показаны все КИ"],
        "trials": picked,
        "registration_rf": case_data()["rf_registration"],
        "rf_2024": case_data()["rf_2024"],
        "note": case_data()["meta"].get("note") if isinstance(case_data()["meta"], dict)
        else "",
    }


def alias_index(candidates: dict) -> dict[str, str]:
    """{нормализованный алиас: id кандидата} для поиска контекста по коду/МНН."""
    idx = {}
    for cid, c in candidates.items():
        for a in [cid, c.get("name", ""), *c.get("aliases", [])]:
            if a:
                idx.setdefault(_norm(a), cid)
    return idx


def find_candidate(candidates: dict, names: list[str]) -> str | None:
    idx = alias_index(candidates)
    for n in names:
        cid = idx.get(_norm(n))
        if cid:
            return cid
    return None


def resolve_context(candidates: dict, rf_context: dict) -> dict:
    """rf_context с ключами-алиасами → ключи id кандидатов. Плюс досье команды."""
    idx = alias_index(candidates)
    out: dict[str, dict] = {}
    for key, ctx in rf_context.items():
        if key.startswith("_") or key == "EXAMPLE":
            continue
        cid = key if key in candidates else idx.get(_norm(key))
        if cid:
            out.setdefault(cid, {}).update(ctx)
    for key, d in team_master().get("dossiers", {}).items():
        cid = find_candidate(candidates, d["aliases"])
        if cid:
            ctx = out.setdefault(cid, {})
            ctx.setdefault("team_dossier", key)
            if d.get("scale"):
                ctx.setdefault("scale", {}).update(
                    {k: v for k, v in d["scale"].items() if k not in ctx.get("scale", {})})
    return out


def team_dossier(key: str) -> dict | None:
    return team_master().get("dossiers", {}).get(key)
