"""Модель годовой потребности и выручки в РФ (bottom-up, по слайду кейса).

  Достижимые пациенты/год = когорта × доля по линии/биомаркеру × доступ к терапии × доля назначений
  Режим "annual_cohort" (как учебный пример кейса): каждый пациент года проходит полный курс.
     1000 × 60% × 20% = 120 пациентов × 6 мес × 1 уп/мес = 720 уп × 40 000 ₽ = 28,8 млн ₽
  Режим "monthly": новые пациенты распределены по месяцам; активные в месяце t = начавшие в
     последние duration_months месяцев. Продолжающие (начали раньше) переходят между годами.
  Выручка = упаковки × нетто-цена (без НДС − скидки/ребейты); доля растёт по ramp после запуска.

Каждый параметр хранит source: источник и дату или «допущение» — редактируется в UI/JSON.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

SCENARIOS = {
    "low": {"price": 0.8, "uptake": 0.6, "launch_shift": 1},
    "base": {"price": 1.0, "uptake": 1.0, "launch_shift": 0},
    "high": {"price": 1.15, "uptake": 1.4, "launch_shift": 0},
}


@dataclass
class MarketParams:
    cohort: float  # пациентов с показанием в РФ в год
    line_biomarker_share: float  # доля по линии терапии / биомаркеру
    access_share: float  # доступ к терапии (ЖНВЛП, закупки, регион)
    uptake_share: float  # пиковая доля назначений препарата
    duration_months: float  # длительность курса на пациента
    packs_per_month: float
    net_price_rub: float  # без НДС, после скидок
    launch_year: int
    ramp: list[float] = field(default_factory=lambda: [0.3, 0.6, 0.85, 1.0, 1.0])
    mode: str = "annual_cohort"
    sources: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def apply_scenario(params: MarketParams, scenario: str) -> MarketParams:
    s = SCENARIOS[scenario]
    p = copy.deepcopy(params)
    p.net_price_rub *= s["price"]
    p.uptake_share = min(1.0, p.uptake_share * s["uptake"])
    p.launch_year += s["launch_shift"]
    return p


def treated_patients(p: MarketParams, ramp: float = 1.0) -> float:
    return p.cohort * p.line_biomarker_share * p.access_share * p.uptake_share * ramp


def forecast(params: MarketParams, years: int = 5, scenario: str = "base") -> dict:
    p = apply_scenario(params, scenario)
    ramps = [p.ramp[min(i, len(p.ramp) - 1)] for i in range(years)]
    rows = []
    if p.mode == "annual_cohort":
        for i, ramp in enumerate(ramps):
            patients = treated_patients(p, ramp)
            packs = patients * p.duration_months * p.packs_per_month
            rows.append(_row(p, i, ramp, patients, patients, 0.0, packs))
    else:
        dur = max(1, int(round(p.duration_months)))
        new = [treated_patients(p, ramps[m // 12]) / 12 for m in range(12 * years)]
        for i, ramp in enumerate(ramps):
            months = range(12 * i, 12 * i + 12)
            active = [sum(new[max(0, t - dur + 1) : t + 1]) for t in months]
            started = sum(new[t] for t in months)
            continuing = sum(active) / 12 - started / 12
            packs = sum(active) * p.packs_per_month
            rows.append(_row(p, i, ramp, treated_patients(p, ramp), started, continuing, packs))
    return {
        "scenario": scenario,
        "launch_year": p.launch_year,
        "net_price_rub": round(p.net_price_rub, 2),
        "uptake_share": round(p.uptake_share, 4),
        "years": rows,
        "total_revenue_rub": sum(r["revenue_rub"] for r in rows),
    }


def _row(p, i, ramp, patients, started, continuing, packs):
    return {
        "year": p.launch_year + i,
        "ramp": ramp,
        "eligible_treated_patients": round(patients, 1),
        "new_patients": round(started, 1),
        "avg_continuing_patients": round(continuing, 1),
        "packs": round(packs, 1),
        "revenue_rub": round(packs * p.net_price_rub),
    }


def scenarios(params: MarketParams, years: int = 5) -> dict:
    return {name: forecast(params, years, name) for name in SCENARIOS}


def from_dict(data: dict) -> MarketParams:
    allowed = MarketParams.__dataclass_fields__
    return MarketParams(**{k: v for k, v in data.items() if k in allowed})
