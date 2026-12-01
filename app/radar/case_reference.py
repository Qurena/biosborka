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
import unicodedata
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = Path(__file__).parent / "reference" / "case_prostate"
TEAM_MASTER = ROOT / "radar_inputs" / "curated" / "team_master.json"
WATCHLIST = ROOT / "radar_inputs" / "watchlist.json"

# Состояния болезни из дерева организаторов → ключевые слова в conditions/названиях КИ
DISEASE_STATES = {
    "mCRPC": (
        "metastatic castration-resistant",
        "mcrpc",
        "metastatic castration resistant",
        "мкррпж",
    ),
    "nmCRPC": ("non-metastatic castration", "nmcrpc", "нмкррпж"),
    "mHSPC": (
        "hormone-sensitive",
        "hormone sensitive",
        "castration-sensitive",
        "mhspc",
        "mcspc",
        "мгчрпж",
    ),
}
PROSTATE = ("prostate", "предстатель", "рпж", "crpc", "hspc", "cspc", "кррпж")


def _norm(s: str) -> str:
    """Ключ поиска алиаса: Unicode сохраняется (китайские и японские названия не
    превращаются в пустую строку), регистр и знаки препинания отбрасываются."""
    text = unicodedata.normalize("NFKC", s or "").casefold()
    return re.sub(r"[\W_]+", "", text)


@lru_cache(maxsize=1)
def case_data() -> dict:
    out = {}
    for name in ("trials", "drugs", "rf_registration", "criteria", "rf_2024", "rf_2025", "meta"):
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
            items.append(
                {
                    "key": key,
                    "aliases": d["aliases"],
                    "nct_ids": d["tracked_nct"],
                    "why": d.get("action", ""),
                }
            )
    return items


def is_prostate(texts: list[str]) -> bool:
    t = " ".join(texts).lower()
    return any(k in t for k in PROSTATE)


# Состояния болезни с учётом отрицаний (R04): «non-metastatic CRPC» не означает mCRPC.
_STATE_RX = {
    "nmCRPC": r"non[- ]?metastatic,? castrat\w*[- ]?resist|\bnm-?crpc\b|\bm0 crpc\b|"
    r"неметастатическ\w* кастрац|нмкррпж",
    "mCRPC": r"(?<![a-z-])metastatic,? castrat\w*[- ]?resist|\bmcrpc\b|мкррпж|"
    r"(?<!не)метастатическ\w* кастрац\w*[- ]резист|hormone[- ]refractory",
    "mHSPC": r"metastatic,? (hormone|castrat\w*)[- ]?(sensitive|naive)|\bmhspc\b|\bmcspc\b|"
    r"мгчрпж|гормоночувствительн",
    "BCR": r"biochemical\w* (recurren|relaps|failure)|rising psa|биохимическ\w* рецидив",
    "localized": r"locali[sz]ed prostate|clinically locali[sz]ed|локализованн",
}
STATE_LABELS = {
    "nmCRPC": "неметастатический кастрационно-резистентный РПЖ",
    "mCRPC": "метастатический кастрационно-резистентный РПЖ",
    "mHSPC": "метастатический гормоночувствительный РПЖ",
    "BCR": "биохимический рецидив",
    "localized": "локализованный РПЖ",
}
_ARPI = (
    r"(abirateron|enzalutamid|apalutamid|darolutamid|arpi|\bnha\b|androgen receptor "
    r"pathway inhibitor|novel hormonal|ar[- ]targeted|second[- ]generation (anti)?androgen|"
    r"абиратерон|энзалутамид|апалутамид|даролутамид)"
)
_TAXANE = r"(docetaxel|cabazitaxel|taxane|доцетаксел|кабазитаксел|таксан|химиотерап)"


def disease_states(texts: list[str]) -> list[str]:
    t = " ".join(texts).lower()
    found = [s for s, rx in _STATE_RX.items() if re.search(rx, t)]
    # «non-metastatic CRPC» внутри строки не даёт mCRPC
    if "nmCRPC" in found and "mCRPC" in found:
        rest = re.sub(_STATE_RX["nmCRPC"], " ", t)
        if not re.search(_STATE_RX["mCRPC"], rest):
            found.remove("mCRPC")
    return found


def therapy_line(texts: list[str]) -> dict:
    """Предшествующее лечение и биомаркеры по тексту когорты. Неизвестное — None."""
    t = " ".join(texts).lower()
    after = (
        r"(after|following|progress\w* (on|after|following)|prior|previously treated|"
        r"refractory to|resistant to|после|на фоне|предшествующ\w*)"
    )
    prior_arpi = bool(re.search(after + r".{0,60}" + _ARPI, t))
    prior_taxane = bool(re.search(after + r".{0,60}" + _TAXANE, t))
    naive_taxane = bool(
        re.search(
            r"(taxane|chemotherapy|chemo)[- ]na[iï]ve|без (предшествующ\w* )?"
            r"(химиотерап|таксан)|до химиотерап|без таксан",
            t,
        )
    )
    first = bool(re.search(r"first[- ]line|1st[- ]line|treatment[- ]na[iï]ve|первая линия", t))
    if prior_taxane and not naive_taxane:
        line = "post_taxane"
    elif prior_arpi:
        line = "post_arpi"
    elif first or naive_taxane:
        line = "first_line"
    else:
        line = None
    bio = sorted(
        {
            b
            for b, rx in (
                ("PSMA", r"psma"),
                ("HRR", r"\bhrr\b|brca|\batm\b"),
                ("PD-L1", r"pd-?l1"),
                ("AR-V7", r"ar-?v7"),
            )
            if re.search(rx, t)
        }
    )
    return {
        "line": line,
        "prior_arpi": prior_arpi,
        "prior_taxane": prior_taxane and not naive_taxane,
        "biomarkers": bio,
    }


LINE_LABELS = {
    "post_taxane": "после таксанов",
    "post_arpi": "после ARPI без таксанов",
    "first_line": "первая линия или до химиотерапии",
}


def reference_profile(trial: dict) -> dict:
    """Состояние, линия и биомаркер опорного КИ организаторов."""
    ds = trial["disease_state"]
    pop = trial.get("population", "")
    if ds.startswith("нмКРРПЖ"):
        state = "nmCRPC"
    elif ds.startswith("mCRPC") or "гормонорефрактерный" in pop:
        state = "mCRPC"
    elif ds.startswith("mHSPC"):
        state = "mHSPC"
    elif "биохимический рецидив" in ds.lower():
        state = "BCR"
    else:
        state = "ADT"
    return {"state": state, **therapy_line([pop])}


def comparators_for(
    conditions: list[str], titles: list[str] | None = None, cohort: str | None = None
) -> dict | None:
    """С кем сравнивать (кейс 3, R04). Опорные КИ организаторов делятся на «клинически
    сопоставимые» (то же состояние, та же линия, тот же отбор по биомаркеру), «косвенные»
    (то же состояние, другая или неизвестная линия) и «для ручного поиска» (состояние не
    определено). Исследования другого состояния не показываются вовсе."""
    texts = list(conditions) + list(titles or []) + ([cohort] if cohort else [])
    if not is_prostate(texts):
        return None
    states = disease_states(texts)
    me = therapy_line(texts)
    trials = case_data()["trials"]
    base = {
        "disease": "Рак предстательной железы",
        "states": states,
        "state_labels": [STATE_LABELS[s] for s in states],
        "line": me["line"],
        "line_label": LINE_LABELS.get(me["line"]),
        "biomarkers": me["biomarkers"],
        "registration_rf": case_data()["rf_registration"],
        "rf_2024": case_data()["rf_2024"],
        "rf_standard": "Не сверено: стандарт лечения в России требует собственного "
        "российского основания (клинические рекомендации Минздрава).",
        "note": case_data()["meta"].get("note") if isinstance(case_data()["meta"], dict) else "",
    }
    if not states:
        return {
            **base,
            "status": "state_unknown",
            "comparable": [],
            "indirect": [],
            "trials": [],
            "ask": "Уточните состояние болезни и линию терапии. Сравнение подберём "
            "после ответа клинициста, весь справочник открыт для ручного поиска.",
        }
    comparable, indirect = [], []
    for t in trials:
        ref = reference_profile(t)
        if ref["state"] not in states:
            continue
        reasons, limits = [f"то же состояние: {STATE_LABELS.get(ref['state'], ref['state'])}"], []
        same_line = True
        if ref["state"] in ("mCRPC", "mHSPC") or me["line"]:
            if me["line"] is None:
                same_line = False
                limits.append("линия терапии кандидата не определена")
            elif ref["line"] is None:
                same_line = False
                limits.append("линия терапии в опорном КИ не указана")
            elif ref["line"] != me["line"]:
                same_line = False
                limits.append(f"другая линия: {LINE_LABELS.get(ref['line'], ref['line'])}")
            else:
                reasons.append(f"та же линия: {LINE_LABELS[me['line']]}")
        sel = set(ref["biomarkers"]) - set(me["biomarkers"])
        if sel:
            same_line = False
            limits.append("отбор по биомаркеру " + ", ".join(sorted(sel)))
        if len(states) > 1:
            same_line = False
            limits.append("когорта кандидата смешанная")
        row = {
            **t,
            "match": "comparable" if same_line else "indirect",
            "line_label": LINE_LABELS.get(ref["line"]),
            "biomarkers": ref["biomarkers"],
            "why": "; ".join(reasons),
            "limits": "; ".join(limits),
            "design": "контрольная группа: " + t["control"]
            if "нет" not in t["control"].lower()
            else "без контрольной группы",
        }
        (comparable if same_line else indirect).append(row)
    if not comparable and not indirect:
        return {
            **base,
            "status": "no_match",
            "comparable": [],
            "indirect": [],
            "trials": [],
            "ask": "В справочнике ключевых исследований нет данных для этого состояния. "
            "Сравнение нужно искать вручную.",
        }
    return {
        **base,
        "status": "mixed" if len(states) > 1 else "ok",
        "comparable": comparable,
        "indirect": indirect,
        "trials": comparable + indirect,
    }


def alias_index(candidates: dict) -> dict[str, str]:
    """{нормализованный алиас: id кандидата} для поиска контекста по коду/МНН.
    Пустой ключ не создаётся: строка без букв и цифр ни с чем не совпадает."""
    idx = {}
    for cid, c in sorted(candidates.items()):
        for a in [cid, c.get("name", ""), *c.get("aliases", [])]:
            k = _norm(a)
            if k:
                idx.setdefault(k, cid)
    return idx


def find_candidate(candidates: dict, names: list[str]) -> str | None:
    idx = alias_index(candidates)
    for n in names:
        k = _norm(n)
        cid = idx.get(k) if k else None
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
                    {k: v for k, v in d["scale"].items() if k not in ctx.get("scale", {})}
                )
    return out


def team_dossier(key: str) -> dict | None:
    return team_master().get("dossiers", {}).get(key)
