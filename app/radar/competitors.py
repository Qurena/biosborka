# ruff: noqa: E501
"""Активность конкурентов одной молекулы.

Конкурент: другая молекула среза с той же мишенью (по ChEMBL) или с тем же заболеванием
в исследованиях. Общие формулировки заболевания («солидные опухоли», «здоровые
добровольцы») конкурентов не дают, иначе в список попадает половина среза.
Важные события конкурента: опубликованы результаты, решение регулятора, новое исследование
II или III фазы, начат набор в III фазу, остановка.
"""

from __future__ import annotations

import re

GENERIC = re.compile(
    r"^(solid tumou?rs?|advanced solid tumou?rs?|healthy( volunteers?| subjects?| participants?)?|"
    r"cancer|neoplasms?|tumou?rs?|malignanc\w*|lymphoma|leukemia|pain|inflammation|"
    r"pharmacokinetics|bioequivalence|drug interaction\w*|safety|metastatic|advanced|recurrent|"
    r"relapsed|refractory|carcinoma|adenocarcinoma|metastatic cancer|advanced cancer)$",
    re.I,
)
KEY_TYPES = {
    "results_posted",
    "approval",
    "new_indication",
    "rejection",
    "submission",
    "trial_stopped",
}
LATE = ("Phase 2", "Phase 2/3", "Phase 3")
TYPE_RU = {
    "results_posted": "опубликованы результаты",
    "approval": "одобрение регулятора",
    "new_indication": "новое показание",
    "rejection": "отказ регулятора",
    "submission": "подача на регистрацию",
    "trial_stopped": "исследование остановлено",
    "trial_registered": "новое исследование",
    "enrollment_started": "начат набор",
}


def _cond(s: str) -> str:
    s = re.sub(r"\([^)]*\)", " ", (s or "").casefold())
    return re.sub(r"[^\w]+", " ", s).strip()


def _same_disease(a: set[str], b: set[str]) -> str | None:
    for x in a:
        for y in b:
            short = x if len(x) <= len(y) else y
            if x == y or (len(short.split()) >= 2 and len(short) >= 8 and (x in y or y in x)):
                return x if len(x) <= len(y) else y
    return None


def _icd(snap: dict, cid: str) -> set[str]:
    ru = ((snap.get("enrichment") or {}).get(cid) or {}).get("ru") or {}
    return {c[:3] for c in ru.get("icd") or []}


def is_key(e: dict) -> bool:
    t, ph = e["type"], e.get("phase") or ""
    return (
        t in KEY_TYPES
        or (t == "trial_registered" and ph in LATE)
        or (t == "enrollment_started" and ph in ("Phase 2/3", "Phase 3"))
    )


def _targets(snap: dict, cid: str) -> set[str]:
    enr = (snap.get("enrichment") or {}).get(cid) or {}
    return {m["target"] for m in enr.get("mechanisms") or [] if m.get("target")}


def peers(snap: dict, cid: str, limit: int = 40) -> dict[str, str]:
    """Конкуренты молекулы: id → почему конкурент."""
    c = snap["candidates"].get(cid)
    if not c:
        return {}
    conds = {_cond(x) for x in c.get("conditions") or [] if x and not GENERIC.match(_cond(x))}
    tg = _targets(snap, cid)
    icd = _icd(snap, cid)
    out: dict[str, str] = {}
    for oid, o in snap["candidates"].items():
        if oid == cid or not o.get("eligible", True):
            continue
        if tg and tg & _targets(snap, oid):
            out[oid] = "та же мишень"
            continue
        common = _same_disease(
            conds,
            {_cond(x) for x in o.get("conditions") or [] if x and not GENERIC.match(_cond(x))},
        )
        if common:
            out[oid] = "то же заболевание: " + common
        elif icd and icd & _icd(snap, oid):
            out[oid] = "тот же код МКБ: " + ", ".join(sorted(icd & _icd(snap, oid)))
    # сначала мишень, затем по приоритету
    ranked = sorted(
        out,
        key=lambda i: (
            out[i] != "та же мишень",
            -(snap["candidates"][i]["score"].get("priority") or 0),
        ),
    )
    return {i: out[i] for i in ranked[:limit]}


def activity(snap: dict, cid: str, limit: int = 15) -> dict:
    """Важные события конкурентов в срезе, новые сверху."""
    ps = peers(snap, cid)
    items = []
    for oid, why in ps.items():
        o = snap["candidates"][oid]
        for eid in o["event_ids"]:
            e = snap["events"].get(eid)
            if not e or not is_key(e):
                continue
            # конкурент по заболеванию: событие должно касаться того же заболевания
            if why.startswith("то же заболевание: ") and not _same_disease(
                {why.split(": ", 1)[1]}, {_cond(x) for x in e.get("conditions") or []}
            ):
                continue
            items.append(
                {
                    "id": oid,
                    "event_id": eid,
                    "name": o["name"],
                    "why": why,
                    "event": TYPE_RU.get(e["type"], e["type"]),
                    "phase": e.get("phase"),
                    "date": e.get("event_date"),
                    "title": e.get("title"),
                    "url": (e.get("source") or {}).get("url"),
                    "priority": o["score"].get("priority"),
                }
            )
    items.sort(key=lambda x: x["date"] or "", reverse=True)
    world = ((snap.get("enrichment") or {}).get(cid) or {}).get("competitors") or None
    return {
        "peers": len(ps),
        "by_target": sum(v == "та же мишень" for v in ps.values()),
        "names": [
            {"id": i, "name": snap["candidates"][i]["name"], "why": w}
            for i, w in list(ps.items())[:12]
        ],
        "items": items[:limit],
        "total": len(items),
        "world": world,
    }
