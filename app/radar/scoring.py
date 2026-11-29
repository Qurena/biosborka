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


def clinical_axis(c: Candidate, evs: list[Event]) -> dict:
    base = PHASE_SCORE.get(c.max_phase, 0.1)
    notes = [f"макс. фаза {c.max_phase}"]
    if any(e.type == "results_posted" for e in evs):
        base += 0.1
        notes.append("опубликованы результаты")
    if any(e.details.get("allocation") == "RANDOMIZED" for e in evs):
        base += 0.05
        notes.append("есть рандомизированное исследование")
    enrol = max((e.details.get("enrollment") or 0 for e in evs), default=0)
    if enrol >= 100:
        base += 0.05
        notes.append(f"выборка до {enrol}")
    stops = [e.stop_reason for e in evs if e.type == "trial_stopped"]
    if "efficacy" in stops:
        base -= 0.3
        notes.append("остановка по неэффективности")
    return _axis(base, "fact", "; ".join(notes))


def competition_axis(c: Candidate, area_modality_counts: Counter) -> dict:
    n = max(0, area_modality_counts[(c.areas[0], c.modality)] - 1)
    value = 1 / (1 + n / 5)
    return _axis(value, "proxy",
                 f"{n} других кандидатов с тем же направлением ({c.areas[0]}) и модальностью "
                 "в срезе; аналоги РФ — в досье (ГРЛС)")


def rf_need_axis(ctx: dict) -> dict:
    if ctx.get("unmet_need") is None:
        return _axis(None, "missing", "нет данных о потребности РФ (ГРЛС, клинрекомендации)")
    return _axis(ctx["unmet_need"], "manual", ctx.get("unmet_need_why", "внесено вручную"))


def rights_axis(c: Candidate, evs: list[Event], ctx: dict) -> dict:
    if ctx.get("rights_score") is not None:
        return _axis(ctx["rights_score"], "manual", ctx.get("rights_why", "внесено вручную"))
    if any(e.type == "trial_stopped" and e.stop_reason == "business" for e in evs):
        return _axis(0.8, "proxy", "программа остановлена по бизнес-причинам — права, "
                                   "вероятно, доступны; проверить правообладателя и РФ/ЕАПВ")
    if c.sponsor_classes and set(c.sponsor_classes) <= {"OTHER", "OTHER_GOV", "NETWORK"}:
        return _axis(0.6, "proxy", "академический/государственный спонсор — вероятна лицензия")
    return _axis(None, "missing", "патентные семьи и права на РФ не проверены")


def feasibility_axis(c: Candidate, profile: dict) -> dict:
    fit = profile["technology_fit"].get(c.modality, profile["technology_fit"]["other"])
    basis = "manual" if fit["fit"] is not None else "missing"
    return _axis(fit["fit"], basis, f"{c.modality}: {fit['route']} ({fit['entry']})")


def stop_factors(c: Candidate, evs: list[Event], ctx: dict) -> list[str]:
    out = []
    if any(e.type == "trial_stopped" and e.stop_reason == "safety" for e in evs):
        out.append("остановка исследования по безопасности")
    if c.known_approved_us and not any(e.type == "approval" for e in evs):
        out.append("уже одобрен в США ранее — не новая молекула")
    if ctx.get("grls_registered"):
        out.append("уже зарегистрирован в РФ (ГРЛС)")
    if ctx.get("patent_blocking"):
        out.append("подтверждён блокирующий патент в РФ/ЕАПВ")
    return out


def score_candidate(c, evs, profile, counts, ctx=None) -> dict:
    ctx = ctx or {}
    axes = {
        "clinical": clinical_axis(c, evs),
        "competition": competition_axis(c, counts),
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


def _next_trigger(c: Candidate, evs: list[Event]) -> str:
    upcoming = sorted(
        e.details.get("primary_completion")
        for e in evs
        if e.details.get("primary_completion_type") == "ESTIMATED"
        and e.details.get("primary_completion")
    )
    if upcoming:
        return (f"данные по первичной конечной точке (ожид. {upcoming[0]}) "
                "или переход в следующую фазу")
    if PHASE_ORDER.get(c.max_phase, 0) < PHASE_ORDER["Phase 2"]:
        return "первые данные на людях / старт II фазы"
    return "публикация результатов или регистрационное событие"


def recommend(c: Candidate, evs, axes, score, stops) -> dict:
    trigger = _next_trigger(c, evs)
    missing = [k for k, v in axes.items() if v["value"] is None]
    weakest = min(
        (k for k in axes if axes[k]["value"] is not None),
        key=lambda k: axes[k]["value"],
        default=None,
    )
    risk = (
        f"не хватает данных: {', '.join(missing)}" if missing
        else f"слабая ось: {weakest} — {axes[weakest]['why']}"
    )
    business_stop = any(e.type == "trial_stopped" and e.stop_reason == "business" for e in evs)
    phase = PHASE_ORDER.get(c.max_phase, 0)
    clin = axes["clinical"]["value"] or 0
    feas = axes["feasibility"]["value"] or 0
    if stops:
        action, reason = "снизить приоритет", stops[0]
        trigger = "новые данные, снимающие стоп-фактор"
    elif business_stop and clin >= 0.3:
        action, reason = "лицензирование", (
            "«кладбище молекул»: программа остановлена не из-за безопасности/эффективности, "
            "клинические данные уже получены")
        trigger = "подтверждение доступности прав на РФ/ЕАЭС у правообладателя"
    elif c.modality == "antibody" and score < 70:
        action, reason = "наблюдать", "антитело: мощностей под мАт нет — угроза портфелю, " \
                                      "вход только через лицензию/партнёра"
    elif phase >= PHASE_ORDER["Registration"]:
        action = "производство" if c.modality == "small_molecule" else "лицензирование"
        reason = "одобрен за рубежом, в РФ регистрация не подтверждена"
    elif phase <= PHASE_ORDER["Phase 1"] and not any(e.type == "results_posted" for e in evs):
        action, reason = "наблюдать", "ранняя стадия, клинических результатов ещё нет"
    elif score >= 65 and feas >= 0.6:
        action, reason = "разработка", "сильная клиника и технологический fit площадки"
    elif score >= 50:
        action = "лицензирование"
        reason = ("перспективный актив вне собственной технологической базы" if feas < 0.6
                  else "перспективный актив, нужна проверка прав")
    else:
        action, reason = "наблюдать", "совокупная оценка ниже порога"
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
