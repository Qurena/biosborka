"""Детерминированный скоринг кандидатов: стоп-факторы → взвешенные оси → рекомендация.

Пять осей по критериям кейса: клиника, конкуренты, потребность РФ, права/патенты,
реализуемость на мощностях «Изварино». «Нет данных» ≠ 0: ось без данных исключается из
среднего, а покрытие (coverage) снижает приоритет и показывается в досье.
Каждый балл несёт basis: fact (из источника), proxy (косвенный признак), manual (внесено
вручную с источником) — чтобы жюри видело, на чём держится оценка.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

from app.radar import scale as scale_mod
from app.radar.entities import PHASE_ORDER
from app.radar.models import Candidate, Event

PROFILE_PATH = Path(__file__).parent / "reference" / "izvarino_profile.json"

PHASE_SCORE = {
    "Phase 1 (early)": 0.15,
    "Phase 1": 0.25,
    "Phase 1/2": 0.35,
    "Phase 2": 0.5,
    "Phase 2/3": 0.65,
    "Phase 3": 0.75,
    "Phase 4": 0.8,
    "Registration": 0.9,
}

ACTIONS = ("разработка", "лицензирование", "производство", "наблюдать", "снизить приоритет")


def load_profile(path: Path | None = None) -> dict:
    return json.loads((path or PROFILE_PATH).read_text(encoding="utf-8"))


def _axis(value, basis, why):
    return {"value": None if value is None else round(max(0.0, min(1.0, value)), 3),
            "basis": basis, "why": why}


def clinical_axis(c: Candidate, evs: list[Event], enr: dict | None = None) -> dict:
    enr = enr or {}
    base = PHASE_SCORE.get(c.max_phase, 0.1)
    phase_ru = {"Phase 1 (early)": "ранняя I", "Phase 1": "I", "Phase 1/2": "I–II", "Phase 2": "II",
                "Phase 2/3": "II–III", "Phase 3": "III", "Phase 4": "IV",
                "Registration": "регистрация"}.get(c.max_phase, c.max_phase)
    notes = [f"Самая поздняя стадия: {phase_ru}."]
    if any(e.type == "results_posted" for e in evs):
        base += 0.1
        notes.append("Результаты опубликованы.")
    if any(e.details.get("allocation") == "RANDOMIZED" for e in evs):
        base += 0.05
        notes.append("Есть исследование со случайным распределением пациентов.")
    enrol = max((e.details.get("enrollment") or 0 for e in evs), default=0)
    if enrol >= 100:
        base += 0.05
        notes.append(f"В исследовании до {enrol} участников.")
    stops = [e.stop_reason for e in evs if e.type == "trial_stopped"]
    if "efficacy" in stops:
        base -= 0.3
        notes.append("Одно исследование остановили из-за слабой эффективности.")
    world = (enr.get("chembl") or {}).get("max_phase") or 0
    if world >= 4 or (enr.get("chembl") or {}).get("first_approval"):
        notes.append("По данным ChEMBL молекула уже одобрена в мире.")
    elif world > PHASE_ORDER.get(c.max_phase, 0) / 2 and world >= 3:
        notes.append("По данным ChEMBL в мире молекула уже дошла до III фазы.")
    pubs = (enr.get("publications") or {}).get("count") or 0
    if pubs >= 10:
        base += 0.05
        notes.append(f"О молекуле есть {pubs} публикаций.")
    elif pubs:
        notes.append(f"О молекуле есть {pubs} публикаций, данных пока мало.")
    return _axis(base, "fact", " ".join(notes))


def _top_names(items: list[dict], k: int = 3) -> str:
    return ", ".join((x["name"] or x["id"]).lower() for x in items[:k])


def competition_axis(c: Candidate, area_modality_counts: Counter, enr: dict | None = None) -> dict:
    comp = (enr or {}).get("competitors")
    if comp:
        n = comp["n_late"]
        moa = (comp.get("moa") or "").lower()
        if n:
            why = (f"У молекулы механизм «{moa}». С той же мишенью мы нашли {n} препаратов "
                   f"на поздних стадиях или уже одобренных, например {_top_names(comp['top'])}.")
        else:
            why = (f"У молекулы механизм «{moa}». Других препаратов поздних стадий с той же "
                   "мишенью мы не нашли, кандидат может стать первым в своём классе.")
        return _axis(1 / (1 + n / 3), "fact", why)
    n = max(0, area_modality_counts[(c.areas[0], c.modality)] - 1)
    value = 1 / (1 + n / 5)
    return _axis(value, "proxy",
                 f"В этом срезе ещё {n} молекул того же направления и типа. "
                 "Российские аналоги мы смотрим в досье.")


def rf_need_axis(ctx: dict) -> dict:
    if ctx.get("unmet_need") is not None:
        return _axis(ctx["unmet_need"], "manual", ctx.get("unmet_need_why", "внесено вручную"))
    comp = (ctx.get("enrichment") or {}).get("competitors")
    if comp:
        approved = [x for x in comp["top"] if x["phase"] >= 4]
        if not comp["n_approved"]:
            return _axis(0.75, "proxy", "Одобренных препаратов с тем же механизмом в мире нет, "
                                        "поэтому в России такой терапии, скорее всего, тоже нет. "
                                        "Реестр ГРЛС из нашей сети недоступен, это оценка.")
        return _axis(0.45, "proxy", f"В мире уже одобрено {comp['n_approved']} препаратов "
                                    f"с тем же механизмом, например {_top_names(approved)}. "
                                    "Часть потребности они, вероятно, закрывают. "
                                    "Регистрацию в России мы проверим вручную.")
    return _axis(None, "missing", "Данных о потребности в России пока нет.")


def rights_axis(c: Candidate, evs: list[Event], ctx: dict) -> dict:
    if ctx.get("rights_score") is not None:
        return _axis(ctx["rights_score"], "manual", ctx.get("rights_why", "внесено вручную"))
    if any(e.type == "trial_stopped" and e.stop_reason == "business" for e in evs):
        return _axis(0.8, "proxy", "Программу остановили по деловым причинам, поэтому права, "
                                   "скорее всего, доступны. Это нужно подтвердить "
                                   "у правообладателя.")
    enr = ctx.get("enrichment") or {}
    rp = enr.get("rospatent")
    if rp is not None:
        if rp["n_granted"]:
            last = rp["latest"] or {}
            return _axis(0.3, "fact", f"В базе Роспатента мы нашли {rp['n_granted']} выданных "
                                      "патентов России или ЕАПВ, где упоминается молекула. "
                                      f"Самый свежий опубликован {last.get('published', '')}. "
                                      "Для работы в России понадобится лицензия.")
        if rp["n_ru_ea"]:
            return _axis(0.5, "fact", f"В базе Роспатента мы нашли {rp['n_ru_ea']} заявок России "
                                      "или ЕАПВ без выданного патента. Права нужно уточнить "
                                      "у правообладателя.")
        return _axis(0.75, "proxy", "В базе Роспатента патентов с этим названием мы не нашли. "
                                    "Молекула может быть защищена под химическим названием, "
                                    "окончательно это проверит патентный поверенный.")
    if c.sponsor_classes and set(c.sponsor_classes) <= {"OTHER", "OTHER_GOV", "NETWORK"}:
        return _axis(0.6, "proxy", "Спонсор академический или государственный, "
                                   "такие охотно дают лицензии.")
    ob = enr.get("orange_book")
    if ob and ob.get("last_expiry"):
        year = int(ob["last_expiry"][:4])
        kind = "на само вещество" if ob.get("substance_patent") else "на препарат"
        if year <= 2029:
            return _axis(0.8, "proxy", f"Патенты США {kind} истекают в {year} году. "
                                       "Окно для собственного производства скоро откроется.")
        return _axis(0.3 if ob.get("substance_patent") else 0.45, "proxy",
                     f"В США действуют патенты {kind} до {year} года. Скорее всего, у них есть "
                     "евразийские аналоги, поэтому для России понадобится лицензия.")
    if enr.get("chembl") and "INDUSTRY" in (c.sponsor_classes or []):
        return _axis(0.4, "proxy", "Молекулу развивает компания-спонсор, такие молекулы обычно "
                                   "защищены свежими патентами. Для России, скорее всего, "
                                   "понадобится лицензия.")
    return _axis(None, "missing", "Патенты и права на Россию мы ещё не проверили.")


def feasibility_axis(c: Candidate, profile: dict) -> dict:
    fit = profile["technology_fit"].get(c.modality, profile["technology_fit"]["other"])
    basis = "manual" if fit["fit"] is not None else "missing"
    return _axis(fit["fit"], basis, fit["route"])


def stop_factors(c: Candidate, evs: list[Event], ctx: dict) -> list[str]:
    out = []
    if any(e.type == "trial_stopped" and e.stop_reason == "safety" for e in evs):
        out.append("исследование остановили из-за проблем с безопасностью")
    if c.known_approved_us and not any(e.type == "approval" for e in evs):
        out.append("препарат уже одобрен в США и новой молекулой не считается")
    if ctx.get("grls_registered"):
        out.append("препарат уже зарегистрирован в России (ГРЛС)")
    if ctx.get("patent_blocking"):
        out.append("в России действует блокирующий патент")
    return out


def score_candidate(c, evs, profile, counts, ctx=None) -> dict:
    ctx = ctx or {}
    enr = ctx.get("enrichment") or {}
    axes = {
        "clinical": clinical_axis(c, evs, enr),
        "competition": competition_axis(c, counts, enr),
        "rf_need": rf_need_axis(ctx),
        "rights": rights_axis(c, evs, ctx),
        "feasibility": feasibility_axis(c, profile),
    }
    weights = profile["weights"]
    present = {k: v for k, v in axes.items() if v["value"] is not None}
    coverage = sum(weights[k] for k in present)
    score = (
        sum(weights[k] * v["value"] for k, v in present.items()) / coverage * 100
        if coverage else 0.0
    )
    stops = stop_factors(c, evs, ctx)
    priority = 0.0 if stops else score * (0.6 + 0.4 * coverage)
    rec = recommend(c, evs, axes, score, stops)
    # Ручной разбор аналитика главнее автоматического совета (стоп-факторы главнее всего).
    team_route = ctx.get("team_route")
    if team_route in ACTIONS and not stops and team_route != rec["action"]:
        rec["auto_action"] = rec["action"]
        rec["action"] = team_route
        rec["main_reason"] = ctx.get("team_reason") or rec["main_reason"]
    elif team_route in ACTIONS and ctx.get("team_reason") and not stops:
        rec["main_reason"] = ctx["team_reason"]
    queue = scale_mod.evaluate(scale_inputs(axes, ctx)).to_dict()
    return {
        "scale": queue,
        "score": round(score, 1),
        "coverage": round(coverage, 2),
        "priority": round(priority, 1),
        "axes": axes,
        "stop_factors": stops,
        **rec,
    }


AXIS_TO_DOMAIN = {"clinical": "clinical", "rf_need": "access", "competition": "competition",
                  "rights": "rights", "feasibility": "execution"}


def scale_inputs(axes: dict, ctx: dict) -> dict:
    """Оси радара (0–1) → домены шкалы 0–4. Факт — точка ±0,5 (фаза — косвенная мера
    доказательности), прокси — коридор ±1, ручная оценка — точка. Экономика — только из
    денежного вклада маршрута (ctx.economics_mrub) или ручной оценки. Ручная оценка домена
    (ctx.scale) всегда главнее автоматической."""
    out = {}
    for axis, domain in AXIS_TO_DOMAIN.items():
        ax = axes.get(axis)
        if not ax or ax["value"] is None:
            continue
        v = 4 * ax["value"]
        spread = {"fact": 0.5, "proxy": 1.0}.get(ax["basis"], 0.0)
        out[domain] = scale_mod.DomainScore(round(max(0.0, v - spread), 3),
                                            round(min(4.0, v + spread), 3), ax["basis"],
                                            ax["why"])
    if ctx.get("economics_mrub") is not None:
        out["economics"] = scale_mod.DomainScore(
            scale_mod.money_to_score(ctx["economics_mrub"]), None, "manual",
            f"вклад маршрута {ctx['economics_mrub']} млн ₽ (пороги 0 и 50 млн ₽)")
    for domain, v in (ctx.get("scale") or {}).items():
        if domain in scale_mod.DOMAINS and v is not None:
            out[domain] = scale_mod._as_domain(v)
    return out


# Тексты рекомендаций пишутся от лица команды полными фразами, без внутренних ключей,
# противительных союзов и тире: их читает эксперт заказчика, а не разработчик.
AXIS_LABELS = {"clinical": "клинических данных", "competition": "конкурентах",
               "rf_need": "потребности в России", "rights": "правах на препарат",
               "feasibility": "возможностях площадки"}
AXIS_WEAK = {"clinical": "Клинические данные пока слабые.",
             "competition": "У молекулы много конкурентов с тем же механизмом.",
             "rf_need": "Потребность в России невысокая.",
             "rights": "Права на Россию могут быть недоступны.",
             "feasibility": "Площадка компании плохо подходит для такой технологии."}


def _ru_date(iso: str) -> str:
    parts = iso.split("-")
    return ".".join(reversed(parts)) if len(parts) == 3 else iso


def _join_ru(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " и " + items[-1]


def _next_trigger(c: Candidate, evs: list[Event]) -> str:
    upcoming = sorted(
        e.details.get("primary_completion")
        for e in evs
        if e.details.get("primary_completion_type") == "ESTIMATED"
        and e.details.get("primary_completion")
    )
    if upcoming:
        return (f"Вернёмся к решению, когда появятся результаты основного исследования. "
                f"Спонсор ожидает их к {_ru_date(upcoming[0])}.")
    if PHASE_ORDER.get(c.max_phase, 0) < PHASE_ORDER["Phase 2"]:
        return "Вернёмся к решению после первых данных на людях или старта II фазы."
    return "Вернёмся к решению после публикации результатов или регистрации препарата."


def recommend(c: Candidate, evs, axes, score, stops) -> dict:
    trigger = _next_trigger(c, evs)
    missing = [k for k, v in axes.items() if v["value"] is None]
    weakest = min(
        (k for k in axes if axes[k]["value"] is not None),
        key=lambda k: axes[k]["value"],
        default=None,
    )
    if missing:
        risk = f"Нам пока не хватает данных о {_join_ru([AXIS_LABELS[k] for k in missing])}."
    else:
        risk = AXIS_WEAK.get(weakest, "Явных слабых мест мы не нашли.")
    business_stop = any(e.type == "trial_stopped" and e.stop_reason == "business" for e in evs)
    phase = PHASE_ORDER.get(c.max_phase, 0)
    clin = axes["clinical"]["value"] or 0
    feas = axes["feasibility"]["value"] or 0
    if stops:
        action = "снизить приоритет"
        reason = f"Мы снижаем приоритет, потому что {stops[0]}."
        trigger = "Вернёмся к решению, если новые данные снимут это ограничение."
    elif business_stop and clin >= 0.3:
        action = "лицензирование"
        reason = ("Спонсор остановил программу по деловым причинам. Безопасность и "
                  "эффективность к этому отношения не имеют, клинические данные уже получены. "
                  "Мы советуем обсудить лицензию.")
        trigger = "Вернёмся к решению, когда правообладатель подтвердит свободные права на Россию."
    elif c.modality == "antibody" and score < 70:
        action = "наблюдать"
        reason = ("Это антитело. Мощностей для выпуска антител у компании нет, поэтому мы "
                  "советуем следить за ним как за возможным конкурентом портфеля.")
    elif phase >= PHASE_ORDER["Registration"]:
        action = "производство" if c.modality == "small_molecule" else "лицензирование"
        reason = ("Препарат уже одобрен за рубежом. Регистрации в России мы не нашли, поэтому "
                  + ("советуем оценить собственное производство."
                     if action == "производство" else "советуем обсудить лицензию."))
    elif phase <= PHASE_ORDER["Phase 1"] and not any(e.type == "results_posted" for e in evs):
        action = "наблюдать"
        reason = ("Исследование на ранней стадии, клинических результатов ещё нет. "
                  "Мы советуем следить за программой.")
    elif score >= 65 and feas >= 0.6:
        action = "разработка"
        reason = ("Клинические данные сильные, и площадка компании подходит для такой молекулы. "
                  "Мы советуем собственную разработку.")
    elif score >= 50:
        action = "лицензирование"
        reason = ("Актив перспективный. Технология выходит за рамки нынешних мощностей, "
                  "поэтому мы советуем лицензирование." if feas < 0.6 else
                  "Актив перспективный. Мы советуем лицензирование после проверки прав.")
    else:
        action = "наблюдать"
        reason = "Совокупная оценка пока ниже порога. Мы советуем следить за программой."
    return {"action": action, "main_reason": reason, "main_risk": risk,
            "revision_trigger": trigger}


def score_all(candidates, events_by_id, profile=None, rf_context=None) -> dict[str, dict]:
    profile = profile or load_profile()
    rf_context = rf_context or {}
    counts = Counter((c.areas[0], c.modality) for c in candidates)
    out = {}
    for c in candidates:
        evs = [events_by_id[i] for i in c.event_ids if i in events_by_id]
        out[c.id] = score_candidate(c, evs, profile, counts, rf_context.get(c.id))
    return out


def sigmoid(x: float) -> float:  # используется в сценарном PoS (market.py)
    return 1 / (1 + math.exp(-x))
