"""Детерминированные расчёты для кейса по РПЖ: формулы из материалов организаторов
(Prostate_Cancer_Data_and_Cases.docx, лист «Пример ФЭ» справочника КИ) и помесячная модель
спроса команды (Izvarino_Master v0.7, листы «Вводы BMS», «Спрос BMS», «Порог сделки»).

Ни одна функция не подставляет значения по умолчанию вместо данных: неизвестный вход → None
в результате и пометка, чего не хватает. Каждая формула записана в docstring, чтобы эксперт
мог пересчитать вручную.
"""

from __future__ import annotations

import calendar
import math
from dataclasses import asdict, dataclass, field
from datetime import date

MONTHS_RU = ("Янв", "Фев", "Мар", "Апр", "Май", "Июн", "Июл", "Авг", "Сен", "Окт", "Ноя", "Дек")


# ---------- 1. Когорта и динамика ----------


def cagr(n_start: float, n_end: float, years: float) -> float | None:
    """CAGR = (N_конец / N_начало)^(1/t) − 1. При нулевой базе или t ≤ 0 не считается."""
    if n_start is None or n_end is None or n_start <= 0 or years <= 0 or n_end < 0:
        return None
    return (n_end / n_start) ** (1 / years) - 1


def funnel(base: float, steps: list[tuple[str, float]]) -> list[dict]:
    """Последовательные доли: N_k = N_{k−1} × доля_k. Пример кейса 2:
    10 000 × 0,7 × 0,12 = 840 → × 0,6 = 504 → × 0,8 ≈ 403 старта."""
    rows = [{"step": "Исходная группа", "share": None, "n": base}]
    n = base
    for label, share in steps:
        if share is None:
            rows.append({"step": label, "share": None, "n": None, "missing": True})
            n = None
            continue
        if not 0 <= share <= 1:
            raise ValueError(f"Доля «{label}» вне 0–1: {share}")
        n = None if n is None else n * share
        rows.append({"step": label, "share": share, "n": n})
    return rows


# ---------- 3. Сравнение с конкурентами ----------


def cer(cost_per_patient: float, effect_per_patient: float) -> float | None:
    """CER = средние затраты / средний эффект (₽ за год жизни, за ответ и т. п.)."""
    if effect_per_patient in (None, 0) or cost_per_patient is None:
        return None
    return cost_per_patient / effect_per_patient


def icer(cost_new: float, effect_new: float, cost_ref: float, effect_ref: float) -> dict:
    """ICER = (C_new − C_ref) / (E_new − E_ref). При ΔE = 0 показываем только ΔC."""
    dc, de = cost_new - cost_ref, effect_new - effect_ref
    if de == 0:
        return {
            "delta_cost": dc,
            "delta_effect": 0.0,
            "icer": None,
            "position": "Эффект не различается — сравнивайте только затраты",
        }
    if de > 0 and dc <= 0:
        pos = "Доминирует: больше эффект, не больше затраты"
    elif de < 0 and dc >= 0:
        pos = "Доминируется: меньше эффект, не меньше затраты"
    elif de > 0:
        pos = "Больше эффект и затраты"
    else:
        pos = "Меньше эффект и затраты"
    return {"delta_cost": dc, "delta_effect": de, "icer": dc / de, "position": pos}


def qaly(pf_years: float, pp_years: float, u_pf: float, u_pp: float, ae_loss: float = 0.0) -> float:
    """QALY = время без прогрессирования × utility + время после прогрессирования × utility
    − потери из-за НЯ."""
    for u in (u_pf, u_pp):
        if not 0 <= u <= 1:
            raise ValueError("Utility должна быть в 0–1")
    return pf_years * u_pf + pp_years * u_pp - ae_loss


def budget_impact(eligible: float, switch_share: float, extra_cost_per_patient: float) -> dict:
    """Влияние на бюджет за год = подходящие × доля замещения × доп. затраты на пациента."""
    if eligible is None or eligible < 0:
        raise ValueError("eligible: число пациентов не может быть отрицательным")
    if switch_share is None or not 0 <= switch_share <= 1:
        raise ValueError("switch_share: доля замещения должна быть в 0–1")
    patients = eligible * switch_share
    return {"patients_on_new": patients, "extra_budget_rub": patients * extra_cost_per_patient}


def ltv(continuation: list[float], units_per_cycle: float, net_price_per_unit: float) -> float:
    """LTV = Σ_k доля продолжающих на цикле k × объём на цикл × чистая цена (выручка компании)."""
    return sum(continuation) * units_per_cycle * net_price_per_unit


# ---------- 4. Потребность в препарате ----------


def patient_cycles(starts: float, continuation: list[float]) -> float:
    """Пациенто-циклы = начавшие × Σ доли продолжающих на начало цикла k.
    Пример кейса 4: 100 × (1 + 0,8 + 0,6) = 240 → при 1 уп/цикл — 240 упаковок."""
    if any(x is None or not 0 <= x <= 1 for x in continuation):
        raise ValueError("continuation: доли продолжающих должны быть в 0–1")
    if starts is None or starts < 0:
        raise ValueError("starts: число начавших не может быть отрицательным")
    if continuation and continuation[0] != 1:
        raise ValueError("Доля на первом цикле должна быть 1 (все начавшие)")
    if any(b > a for a, b in zip(continuation, continuation[1:], strict=False)):
        raise ValueError("Доля продолжающих не может расти от цикла к циклу")
    return starts * sum(continuation)


def quick_cost_per_patient(monthly_cost: float, median_pfs_months: float) -> float:
    """Быстрый ориентир кейса 4: месячная стоимость × медиана PFS (помечать как допущение)."""
    return monthly_cost * median_pfs_months


def dose_units(mg_per_dose: float | None, mg_per_unit: float | None) -> int | None:
    """Целое число единиц формы на приём; при неделимой дозе — None (считаем в мг)."""
    if not mg_per_dose or not mg_per_unit:
        return None
    q = mg_per_dose / mg_per_unit
    return int(q) if abs(q - round(q)) < 1e-9 else None


@dataclass
class DemandInputs:
    """Вводы IN01–IN11 листа «Вводы BMS». None = нет данных (расчёт останавливается на шаге)."""

    annual_new_entries: float | None  # IN01, уникальные новые входы в линию за год
    access_share: float | None  # IN02
    uptake_share: float | None  # IN03, доля назначений среди имеющих доступ
    months_on_therapy: int | None  # IN04, полных календарных месяцев
    launch_year: int  # IN05
    launch_month: int = 1  # IN06
    mg_per_dose: float | None = None  # IN07
    doses_per_day: float | None = None  # IN08
    mg_per_unit: float | None = None  # IN09
    units_per_pack: float | None = None  # IN10
    net_price_per_pack: float | None = None  # IN11, ₽ без НДС после скидок
    conventional_price_per_patient_month: float | None = None  # архивный режим v0.5
    horizon_years: int = 1
    sources: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def monthly_starts(inp: DemandInputs) -> float | None:
    if None in (inp.annual_new_entries, inp.access_share, inp.uptake_share):
        return None
    return inp.annual_new_entries * inp.access_share * inp.uptake_share / 12


def demand(inp: DemandInputs) -> dict:
    """Помесячный спрос. Пациент входит 1-го числа месяца старта, лечится без пауз
    months_on_therapy полных месяцев. До месяца запуска стартов нет. Старты внутри года
    равномерны (ожидание, дробные значения допустимы). Упаковки выдаются целыми на пациента:
    новые упаковки месяца = ceil(накопл. потребность в ед.) − ceil(накопл. до месяца);
    остаток после выхода другому пациенту не передаётся."""
    if not 1 <= inp.launch_month <= 12:
        raise ValueError("launch_month: месяц запуска 1–12")
    for name in ("access_share", "uptake_share"):
        v = getattr(inp, name)
        if v is not None and not 0 <= v <= 1:
            raise ValueError(f"{name}: доля должна быть в 0–1")
    for name in (
        "annual_new_entries",
        "mg_per_dose",
        "doses_per_day",
        "mg_per_unit",
        "units_per_pack",
        "net_price_per_pack",
        "conventional_price_per_patient_month",
    ):
        v = getattr(inp, name)
        if v is not None and v < 0:
            raise ValueError(f"{name}: значение не может быть отрицательным")
    if inp.months_on_therapy is not None and inp.months_on_therapy < 1:
        raise ValueError("months_on_therapy: длительность курса не меньше 1 месяца")
    missing = [
        k
        for k, v in (
            ("IN01", inp.annual_new_entries),
            ("IN02", inp.access_share),
            ("IN03", inp.uptake_share),
            ("IN04", inp.months_on_therapy),
        )
        if v is None
    ]
    per_month = monthly_starts(inp)
    units_per_dose = dose_units(inp.mg_per_dose, inp.mg_per_unit)
    can_units = units_per_dose is not None and inp.doses_per_day is not None
    can_packs = can_units and bool(inp.units_per_pack)
    rows = []
    months = [(inp.launch_year + y, m) for y in range(inp.horizon_years) for m in range(1, 13)]
    # Старты по месяцам горизонта
    starts = []
    for y, m in months:
        launched = (y, m) >= (inp.launch_year, inp.launch_month)
        starts.append(
            per_month
            if (per_month is not None and launched)
            else (0.0 if per_month is not None else None)
        )
    dur = inp.months_on_therapy
    for i, (y, m) in enumerate(months):
        days = calendar.monthrange(y, m)[1]
        row = {
            "year": y,
            "month": m,
            "label": f"{MONTHS_RU[m - 1]} {y}",
            "days": days,
            "new": starts[i],
        }
        if per_month is None or dur is None:
            row.update(
                continuing=None,
                on_therapy=None,
                patient_days=None,
                mg=None,
                units=None,
                packs=None,
                revenue_rub=None,
            )
            rows.append(row)
            continue
        on = sum(starts[j] for j in range(max(0, i - dur + 1), i + 1))
        row["on_therapy"] = on
        row["continuing"] = on - starts[i]
        # пациенто-дни: каждый активный пациент — полный месяц
        row["patient_days"] = on * days
        mg = (
            inp.mg_per_dose * inp.doses_per_day * row["patient_days"]
            if inp.mg_per_dose and inp.doses_per_day
            else None
        )
        row["mg"] = mg
        row["units"] = (
            units_per_dose * inp.doses_per_day * row["patient_days"] if can_units else None
        )
        if can_packs:
            packs = 0.0
            for j in range(max(0, i - dur + 1), i + 1):
                if not starts[j]:
                    continue
                packs += starts[j] * _new_packs_for_patient(
                    months, j, i, units_per_dose, inp.doses_per_day, inp.units_per_pack
                )
            row["packs"] = packs
        else:
            row["packs"] = None
        row["revenue_rub"] = (
            row["packs"] * inp.net_price_per_pack
            if row["packs"] is not None and inp.net_price_per_pack is not None
            else None
        )
        rows.append(row)
    years = {}
    for r in rows:
        agg = years.setdefault(
            r["year"],
            {
                "year": r["year"],
                "new": 0.0,
                "patient_months": 0.0,
                "packs": 0.0,
                "revenue_rub": 0.0,
                "mg": 0.0,
            },
        )
        for key, src in (
            ("new", "new"),
            ("patient_months", "on_therapy"),
            ("packs", "packs"),
            ("revenue_rub", "revenue_rub"),
            ("mg", "mg"),
        ):
            if agg[key] is None or r.get(src) is None:
                agg[key] = None
            else:
                agg[key] += r[src]
    conventional = None
    if inp.conventional_price_per_patient_month and per_month is not None and dur:
        price = inp.conventional_price_per_patient_month
        conventional = [
            {
                "year": y["year"],
                "units": y["patient_months"],
                "revenue_rub": y["patient_months"] * price,
            }
            for y in years.values()
        ]
    readiness = {
        "duration": dur is not None,
        "regimen": bool(inp.mg_per_dose and inp.doses_per_day),
        "unit": units_per_dose is not None,
        "pack": bool(inp.units_per_pack),
        "price": inp.net_price_per_pack is not None,
        "starts": per_month is not None,
    }
    # Чего не хватает для оборота в физических упаковках (IN07–IN11): отдельно от IN01–IN04
    missing_revenue = [
        code
        for code, ok in (
            ("IN07", bool(inp.mg_per_dose)),
            ("IN08", bool(inp.doses_per_day)),
            ("IN09", bool(inp.mg_per_unit)),
            ("IN10", bool(inp.units_per_pack)),
            ("IN11", inp.net_price_per_pack is not None),
        )
        if not ok
    ]
    return {
        "inputs": inp.to_dict(),
        "monthly_starts": per_month,
        "missing": missing,
        "missing_revenue": missing_revenue,
        "revenue_basis": "physical"
        if not missing_revenue and not missing
        else ("conventional" if conventional else None),
        "readiness": readiness,
        "months": rows,
        "years": list(years.values()),
        "conventional": conventional,
    }


def _new_packs_for_patient(
    months, start_idx, idx, units_per_dose, doses_per_day, units_per_pack
) -> int:
    """Новые упаковки одного пациента в месяце idx (старт в start_idx)."""
    cum_before = sum(calendar.monthrange(*months[k])[1] for k in range(start_idx, idx))
    cum_now = cum_before + calendar.monthrange(*months[idx])[1]
    per_day = units_per_dose * doses_per_day
    need_now = math.ceil(round(cum_now * per_day / units_per_pack, 9))
    need_before = math.ceil(round(cum_before * per_day / units_per_pack, 9))
    return need_now - need_before


def regimen_28d(mg_per_dose: float, doses_per_day: float, mg_per_unit: float) -> dict:
    """Сравнение режимов за 28 дней: 300 мг × 2 → 16 800 мг = 168 ед. по 100 мг."""
    mg = mg_per_dose * doses_per_day * 28
    u = dose_units(mg_per_dose, mg_per_unit)
    return {"mg_28d": mg, "units_28d": None if u is None else u * doses_per_day * 28}


# ---------- 5. Сделка: приведённые объёмы и порог потока ----------


def discount_factor(year: int, rate: float, valuation: date) -> float:
    """Денежный поток года — на 31.12; t = (год + 1) − (год оценки + месяц оценки / 12).
    Для оценки 30.06.2025 поток 2028 года дисконтируется на 3,5 года."""
    t = (year + 1) - (valuation.year + valuation.month / 12)
    return (1 + rate) ** (-t)


def units_per_unit_flow(
    access_share: float,
    uptake_share: float,
    months_on_therapy: int,
    launch_year: int,
    launch_month: int,
    years: list[int],
) -> list[dict]:
    """Условные единицы (пациенто-месяцы) на 1 человека годового потока по годам.
    Для января запуска, доступа 0,5, доли 0,15 и 6 мес.: первый год 0,35625, далее 0,45."""
    inp = DemandInputs(
        annual_new_entries=1.0,
        access_share=access_share,
        uptake_share=uptake_share,
        months_on_therapy=months_on_therapy,
        launch_year=launch_year,
        launch_month=launch_month,
        horizon_years=max(years) - launch_year + 1 if years else 1,
    )
    res = demand(inp) if years and max(years) >= launch_year else {"years": []}
    by_year = {y["year"]: y["patient_months"] for y in res["years"]}
    return [{"year": y, "units": by_year.get(y, 0.0)} for y in years]


def license_threshold(
    *,
    access_share: float,
    uptake_share: float,
    months_on_therapy: int,
    launch_year: int,
    launch_month: int,
    years: list[int],
    rate: float,
    valuation: date,
    margin_per_unit_rub: float,
    pv_fixed_costs_rub: float,
) -> dict:
    """Порог годового потока N*, при котором приведённая маржа покрывает приведённые
    обязательства: N* = PV(затрат) / (Σ_t ед._t × DF_t × маржа на ед.)."""
    rows = units_per_unit_flow(
        access_share, uptake_share, months_on_therapy, launch_year, launch_month, years
    )
    for r in rows:
        r["df"] = discount_factor(r["year"], rate, valuation)
        r["pv_units"] = r["units"] * r["df"]
    pv_units = sum(r["pv_units"] for r in rows)
    threshold = None
    if margin_per_unit_rub > 0 and pv_units > 0:
        threshold = pv_fixed_costs_rub / (pv_units * margin_per_unit_rub)
    return {
        "rows": rows,
        "pv_units_per_unit_flow": pv_units,
        "threshold_flow": threshold,
        "threshold_flow_ceil": None if threshold is None else math.ceil(threshold),
        "note": (
            "Порог не определён: маржа ≤ 0 или нет объёма в горизонте" if threshold is None else ""
        ),
    }


def npv_for_flow(flow: float, **kw) -> float:
    """Вклад после обязательств = N × Σ ед.×DF × маржа − PV(затрат)."""
    res = license_threshold(**kw)
    return (
        flow * res["pv_units_per_unit_flow"] * kw["margin_per_unit_rub"] - kw["pv_fixed_costs_rub"]
    )


# ---------- Сделка целиком: лист «Сценарий лицензии» (v0.5) ----------


@dataclass
class LicenseParams:
    """Параметры учебного сценария лицензии. Все — допущения команды, если не указан источник."""

    annual_new_entries: float  # новые входы в линию, чел./год
    access_share: float
    uptake_share: float
    months_on_therapy: int
    launch_year: int
    net_price_rub: float  # ₽ за условную упаковку (1 пациенто-месяц), без НДС после скидок
    variable_cost_rub: float  # закупочные и переменные затраты на условную упаковку
    royalty_share: float  # роялти как доля чистой выручки
    fixed_cost_mrub_per_year: float  # постоянные расходы с года запуска
    preparation_mrub: float  # подготовка и регистрация в дату оценки
    upfront_mrub: float  # предложенный аванс в дату оценки
    discount_rate: float
    valuation: str = "2025-06-30"
    first_year: int = 2026
    horizon_years: int = 8
    launch_month: int = 1
    sources: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


LICENSE_SCENARIOS = {
    # Низкий / базовый / высокий — таблица «Допущения о российской когорте…» (команда, v0.5)
    "low": dict(
        annual_new_entries=1000,
        access_share=0.35,
        uptake_share=0.08,
        months_on_therapy=4,
        launch_year=2030,
        net_price_rub=60000,
        variable_cost_rub=45000,
        royalty_share=0.16,
        fixed_cost_mrub_per_year=9,
        preparation_mrub=18,
        upfront_mrub=65,
        discount_rate=0.20,
    ),
    "base": dict(
        annual_new_entries=2000,
        access_share=0.5,
        uptake_share=0.15,
        months_on_therapy=6,
        launch_year=2028,
        net_price_rub=90000,
        variable_cost_rub=35000,
        royalty_share=0.12,
        fixed_cost_mrub_per_year=6,
        preparation_mrub=12,
        upfront_mrub=52,
        discount_rate=0.16,
    ),
    "high": dict(
        annual_new_entries=3500,
        access_share=0.65,
        uptake_share=0.22,
        months_on_therapy=8,
        launch_year=2027,
        net_price_rub=110000,
        variable_cost_rub=30000,
        royalty_share=0.08,
        fixed_cost_mrub_per_year=4,
        preparation_mrub=10,
        upfront_mrub=40,
        discount_rate=0.12,
    ),
}


def license_deal(p: LicenseParams) -> dict:
    """Предельный аванс = Σ ед.×DF × (цена×(1−роялти) − перем. затраты) − PV(пост. расходов)
    − подготовка. Вклад после аванса = предельный аванс − предложенный аванс.
    Безубыточная цена: вклад после аванса = 0. Порог потока: то же при варьировании входов."""
    errors = []
    for name in ("access_share", "uptake_share", "royalty_share"):
        v = getattr(p, name)
        if v is None or not 0 <= v <= 1:
            errors.append(f"{name}: доля должна быть в 0–1")
    if p.months_on_therapy is None or p.months_on_therapy < 1:
        errors.append("months_on_therapy: длительность курса ≥ 1 мес.")
    if p.discount_rate is None or p.discount_rate <= -1:
        errors.append("discount_rate: ставка дисконтирования > −100%")
    if not 1 <= p.horizon_years <= 30:
        errors.append("horizon_years: горизонт 1–30 лет")
    for name in (
        "annual_new_entries",
        "net_price_rub",
        "variable_cost_rub",
        "fixed_cost_mrub_per_year",
        "preparation_mrub",
        "upfront_mrub",
    ):
        v = getattr(p, name)
        if v is None or v < 0:
            errors.append(f"{name}: значение не может быть отрицательным")
    if errors:
        return {"ok": False, "errors": errors, "params": p.to_dict()}
    valuation = date.fromisoformat(p.valuation)
    years = list(range(p.first_year, p.first_year + p.horizon_years))
    flow = units_per_unit_flow(
        p.access_share,
        p.uptake_share,
        int(p.months_on_therapy),
        int(p.launch_year),
        p.launch_month,
        years,
    )
    margin = p.net_price_rub * (1 - p.royalty_share) - p.variable_cost_rub
    rows, pv_units, pv_fixed, pv_units_flow = [], 0.0, 0.0, 0.0
    for r in flow:
        units = r["units"] * p.annual_new_entries
        fixed = p.fixed_cost_mrub_per_year if r["year"] >= p.launch_year else 0.0
        df = discount_factor(r["year"], p.discount_rate, valuation)
        pv_units += units * df
        pv_units_flow += r["units"] * df
        pv_fixed += fixed * df
        rows.append(
            {
                "year": r["year"],
                "units": units,
                "revenue_mrub": units * p.net_price_rub / 1e6,
                "unit_contribution_mrub": units * margin / 1e6,
                "fixed_mrub": fixed,
                "df": df,
                "pv_units": units * df,
                "pv_fixed_mrub": fixed * df,
            }
        )
    max_upfront = pv_units * margin / 1e6 - pv_fixed - p.preparation_mrub
    after = max_upfront - p.upfront_mrub
    obligations = pv_fixed + p.preparation_mrub + p.upfront_mrub
    breakeven_price = None
    if pv_units > 0 and p.royalty_share < 1:
        breakeven_price = (obligations * 1e6 / pv_units + p.variable_cost_rub) / (
            1 - p.royalty_share
        )
    threshold = None
    if margin > 0 and pv_units_flow > 0:
        threshold = obligations * 1e6 / (pv_units_flow * margin)
    launch_row = next((r for r in rows if r["year"] == p.launch_year), None)
    return {
        "ok": True,
        "params": p.to_dict(),
        "rows": rows,
        "margin_per_unit_rub": margin,
        "margin_share": margin / p.net_price_rub if p.net_price_rub else None,
        "pv_units": pv_units,
        "pv_fixed_mrub": pv_fixed,
        "launch_year_units": launch_row["units"] if launch_row else 0.0,
        "launch_year_revenue_mrub": launch_row["revenue_mrub"] if launch_row else 0.0,
        "max_upfront_mrub": max_upfront,
        "contribution_after_upfront_mrub": after,
        "breakeven_price_rub": breakeven_price,
        "threshold_flow": threshold,
        "threshold_flow_ceil": None if threshold is None else math.ceil(threshold - 1e-9),
        # почему порога нет: нет объёма (доля 0, запуск за горизонтом) или маржа ≤ 0
        "threshold_reason": None
        if threshold is not None
        else ("no_volume" if pv_units_flow <= 0 else "no_margin"),
        "next_step": "Запросить права и условия" if after > 0 else "Пересмотреть условия",
    }


def license_params(scenario: str = "base", **overrides) -> LicenseParams:
    if scenario not in LICENSE_SCENARIOS:
        raise ValueError(f"Неизвестный сценарий: {scenario}")
    base = dict(LICENSE_SCENARIOS[scenario])
    base.update({k: v for k, v in overrides.items() if v is not None})
    allowed = LicenseParams.__dataclass_fields__
    return LicenseParams(**{k: v for k, v in base.items() if k in allowed})
