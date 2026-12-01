"""Пересчёт вывода по кандидату при изменении допущений (шаг кейса 03: «Измените цену,
долю назначений или год запуска. Объясните, как поменялся вывод»).

Цепочка детерминирована: допущения → модель сделки (pharmacoecon.license_deal) → вклад
после аванса → оценка «Экономика» 0–4 (денежная шкала 0–50 млн ₽) → интервал 0–100 и
действие очереди (scale.evaluate) → следующий шаг по сделке. Остальные домены берутся
из среза без изменений, поэтому видно, что именно сдвинуло вывод.
"""

from __future__ import annotations

from app.radar import pharmacoecon as pe
from app.radar import scale as scale_mod

EDITABLE = (
    "net_price_rub",
    "uptake_share",
    "launch_year",
    "access_share",
    "annual_new_entries",
    "months_on_therapy",
    "royalty_share",
    "variable_cost_rub",
    "upfront_mrub",
    "discount_rate",
    "fixed_cost_mrub_per_year",
    "preparation_mrub",
)

# Сценарий сделки привязан к активу (R03). Учебный пример BMS-986365 открывается только явно
# и везде подписан. Для кандидата без собственного профиля денег нет: только список вводов.
TRAINING_ASSET = "BMS-986365"
TRAINING_LABEL = (
    "Учебный сценарий лицензии BMS‑986365. Дата оценки 30.06.2025. Цена, упаковка, "
    "поток пациентов и коммерческие условия — допущения."
)
TRAINING_PROFILE = {
    "asset": TRAINING_ASSET,
    "kind": "training",
    "label": TRAINING_LABEL,
    "indication": "мКРРПЖ после одного предшествующего ARPI",
    "territory": "Россия",
    "line": "после одного ARPI",
    "valuation": "2025-06-30",
    "version": "учебный сценарий, версия 0.5",
    "rights_note": "Наличие патентной семьи — отдельный факт. Доступность прав "
    "в России и условия сделки неизвестны до подтверждения "
    "правообладателя.",
}
REQUIRED_INPUTS = [
    ("annual_new_entries", "Новые входы в линию в России, чел./год", "клиницист"),
    ("access_share", "Доля пациентов с доступом к оплате", "бизнес"),
    ("uptake_share", "Доля назначений среди имеющих доступ", "клиницист"),
    ("months_on_therapy", "Длительность курса, мес.", "клиницист"),
    ("regimen_and_pack", "Режим лечения, единица дозирования и фасовка", "клиницист и бизнес"),
    ("net_price_per_pack", "Чистая цена физической упаковки, ₽", "бизнес"),
    ("net_price_rub", "Чистая цена единицы, ₽", "бизнес"),
    ("variable_cost_rub", "Закупочные и переменные затраты, ₽", "бизнес"),
    ("royalty_share", "Роялти правообладателю, доля", "бизнес"),
    ("upfront_mrub", "Аванс правообладателю, млн ₽", "бизнес"),
    ("launch_year", "Год запуска в России", "бизнес"),
]


def profile_for(ctx: dict | None) -> dict | None:
    """Профиль сделки кандидата из rf_context (license.profile) или None."""
    lic = (ctx or {}).get("license")
    if not lic or not lic.get("profile"):
        return None
    return {
        **lic["profile"],
        "params": {k: v for k, v in lic.items() if k not in ("sources", "profile")},
    }


def for_candidate(
    cand: dict,
    ctx: dict | None,
    scenario: str = "base",
    overrides: dict | None = None,
    mode: str = "own",
) -> dict:
    """Расчёт сделки для кандидата. mode=own — только собственный профиль кандидата;
    mode=training — явный учебный пример BMS-986365 (с подписью и сменой названия)."""
    prof = profile_for(ctx)
    use_pinned = mode == "own" or (
        (prof or {}).get("asset") == TRAINING_ASSET and prof.get("kind") == "training"
    )
    pinned = (ctx or {}) if use_pinned else {}
    demand_profile = pinned.get("demand")
    if mode == "training" and not (use_pinned and prof):
        prof = {**TRAINING_PROFILE, "params": {}}
    context = {"cohort": pinned.get("cohort"), "demand_profile": demand_profile}
    if prof is None:
        return {
            "status": "insufficient_data",
            "candidate": cand["id"],
            "name": cand["name"],
            "message": "Нет собственных вводов для расчёта.",
            "missing": [{"field": f, "label": lab, "ask": who} for f, lab, who in REQUIRED_INPUTS],
            "training_available": TRAINING_ASSET,
            "deal": None,
            "before": None,
            "after": None,
            "changes": [],
            "explanation": [],
            **context,
        }
    # A legacy explicit training request against another candidate uses example economics
    # without applying that candidate's evidence or portfolio score to the example.
    res = compare(cand if use_pinned else {}, scenario, overrides, prof["params"])
    asset = prof.get("asset", cand["name"])
    return {
        "status": "ready",
        "candidate": cand["id"],
        "name": cand["name"],
        "profile": {k: v for k, v in prof.items() if k != "params"},
        "asset": asset,
        "label": prof.get("label"),
        "deal_sources": (pinned.get("license") or {}).get("sources"),
        **context,
        **res,
    }


def _domains_from_snapshot(cand: dict) -> dict:
    sc = (cand.get("score") or {}).get("scale") or {}
    out = {}
    for d, c in (sc.get("contributions") or {}).items():
        if c.get("lo") is not None:
            out[d] = scale_mod.DomainScore(
                c["lo"], c["hi"], c.get("basis", "manual"), c.get("why", "")
            )
    return out


def evaluate_deal(
    cand: dict,
    scenario: str = "base",
    overrides: dict | None = None,
    base_overrides: dict | None = None,
) -> dict:
    """Один расчёт: сделка + шкала. base_overrides — параметры кандидата из rf_context."""
    params = pe.license_params(scenario, **(base_overrides or {}))
    for k, v in (overrides or {}).items():
        if k in EDITABLE and v is not None:
            setattr(params, k, type(getattr(params, k))(v) if getattr(params, k) is not None else v)
    deal = pe.license_deal(params)
    domains = _domains_from_snapshot(cand)
    econ = None
    if deal.get("ok"):
        econ = deal["contribution_after_upfront_mrub"]
        domains["economics"] = scale_mod.DomainScore(
            scale_mod.money_to_score(econ),
            None,
            "manual",
            f"вклад после аванса {econ:.1f} млн ₽ при успехе (сценарий «{scenario}»)",
        )
    queue = scale_mod.evaluate(domains).to_dict()
    return {"deal": deal, "economics_mrub": econ, "scale": queue}


def compare(
    cand: dict,
    scenario: str = "base",
    overrides: dict | None = None,
    base_overrides: dict | None = None,
) -> dict:
    """До/после: что изменилось и почему."""
    before = evaluate_deal(cand, scenario, None, base_overrides)
    after = evaluate_deal(cand, scenario, overrides, base_overrides)
    changes = []
    if before["deal"].get("ok") and after["deal"].get("ok"):
        b, a = before["deal"], after["deal"]
        for key, label, unit in (
            ("launch_year_revenue_mrub", "Выручка в год запуска", "млн ₽"),
            ("contribution_after_upfront_mrub", "Вклад после аванса", "млн ₽"),
            ("max_upfront_mrub", "Предельный аванс", "млн ₽"),
            ("breakeven_price_rub", "Безубыточная цена", "₽"),
            ("threshold_flow", "Порог годового потока", "чел."),
        ):
            if b[key] is not None and a[key] is not None and abs(a[key] - b[key]) > 1e-9:
                changes.append({"metric": label, "before": b[key], "after": a[key], "unit": unit})
    explanation = _explain(before, after, overrides or {})
    return {
        "before": before,
        "after": after,
        "changes": changes,
        "explanation": explanation,
        "overrides": {k: v for k, v in (overrides or {}).items() if k in EDITABLE},
    }


def _explain(before: dict, after: dict, overrides: dict) -> list[str]:
    lines = []
    if not after["deal"].get("ok"):
        return ["Расчёт закрыт: " + "; ".join(after["deal"].get("errors", []))]
    bd, ad = before["deal"], after["deal"]
    names = {
        "net_price_rub": "цена",
        "uptake_share": "доля назначений",
        "launch_year": "год запуска",
        "access_share": "доля доступа",
        "annual_new_entries": "поток пациентов",
        "months_on_therapy": "длительность курса",
        "royalty_share": "роялти",
        "variable_cost_rub": "переменные затраты",
        "upfront_mrub": "аванс",
        "discount_rate": "ставка дисконтирования",
        "fixed_cost_mrub_per_year": "постоянные расходы",
        "preparation_mrub": "подготовка",
    }
    changed = [names[k] for k in overrides if k in names]
    if changed:
        lines.append("Изменено: " + ", ".join(changed) + ".")
    sign_b = bd["contribution_after_upfront_mrub"] > 0
    sign_a = ad["contribution_after_upfront_mrub"] > 0
    lines.append(
        f"Вклад после аванса: {_ru(bd['contribution_after_upfront_mrub'])} → "
        f"{_ru(ad['contribution_after_upfront_mrub'])} млн ₽."
        + (" Знак вклада изменился." if sign_a != sign_b else "")
    )
    if bd["next_step"] != ad["next_step"]:
        lines.append(f"Следующий шаг по сделке: «{bd['next_step']}» → «{ad['next_step']}».")
    else:
        lines.append(f"Следующий шаг по сделке не изменился: «{ad['next_step']}».")
    bs, as_ = before["scale"], after["scale"]
    lines.append(
        f"Шкала 0–100: {_ru(bs['s_min'])}–{_ru(bs['s_max'])} → "
        f"{_ru(as_['s_min'])}–{_ru(as_['s_max'])}; "
        f"действие очереди: «{bs['action']}» → «{as_['action']}»."
    )
    if ad["threshold_flow"] is not None:
        lines.append(
            f"Чтобы сделка окупилась, нужно не меньше {ad['threshold_flow_ceil']} "
            "новых входов в линию в год. Эту цифру мы проверяем у клинициста."
        )
    elif ad.get("threshold_reason") == "no_volume":
        lines.append(
            "Назначений в горизонте нет, поэтому порог потока не определён. Маржа здесь ни при чём."
        )
    else:
        lines.append("Маржа на единицу не больше нуля, поэтому порог потока не существует.")
    return lines


def _ru(x: float) -> str:
    return f"{x:.1f}".replace(".", ",").replace("-", "−")
