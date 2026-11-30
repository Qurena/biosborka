"""Формулы организаторов (DOCX + «Пример ФЭ») и контрольные числа книги Андрея."""

from datetime import date

import pytest

from app.radar import pharmacoecon as pe
from app.radar.pharmacoecon import DemandInputs

approx = pytest.approx


# --- кейс 1: динамика ---
def test_cagr_basic():
    assert pe.cagr(100, 121, 2) == approx(0.10)


@pytest.mark.parametrize("a,b,t", [(0, 10, 2), (10, 20, 0), (None, 5, 1)])
def test_cagr_not_computed(a, b, t):
    assert pe.cagr(a, b, t) is None


# --- кейс 2: воронка 10 000 → 840 → 504 → 403 ---
def test_funnel_case2_example():
    rows = pe.funnel(
        10_000,
        [
            ("пригодный тест", 0.7),
            ("нужный вариант", 0.12),
            ("клинические критерии", 0.6),
            ("начало терапии", 0.8),
        ],
    )
    assert [round(r["n"], 1) for r in rows] == [10000, 7000, 840, 504, 403.2]


def test_funnel_missing_share_propagates_none():
    rows = pe.funnel(1000, [("доступ", None), ("назначение", 0.5)])
    assert rows[1]["missing"] and rows[2]["n"] is None


def test_funnel_rejects_bad_share():
    with pytest.raises(ValueError):
        pe.funnel(100, [("x", 1.2)])


# --- кейс 3: CER / ICER / QALY / бюджет (лист «Пример ФЭ») ---
def test_cer_strategies_a_b():
    assert pe.cer(1_200_000, 2.0) == 600_000
    assert pe.cer(1_800_000, 2.5) == 720_000
    assert pe.cer(100, 0) is None


def test_icer_example():
    r = pe.icer(1_800_000, 2.5, 1_200_000, 2.0)
    assert r["icer"] == approx(1_200_000)
    assert r["delta_cost"] == 600_000 and r["delta_effect"] == approx(0.5)
    assert r["position"] == "Больше эффект и затраты"


@pytest.mark.parametrize(
    "cn,en,pos",
    [(900, 3.0, "Доминирует"), (1500, 1.0, "Доминируется"), (800, 1.5, "Меньше эффект")],
)
def test_icer_quadrants(cn, en, pos):
    assert pe.icer(cn, en, 1000, 2.0)["position"].startswith(pos)


def test_icer_zero_effect_difference():
    r = pe.icer(2000, 2.0, 1000, 2.0)
    assert r["icer"] is None and r["delta_cost"] == 1000


def test_qaly_and_icur():
    qa = pe.qaly(1.0, 1.0, 0.8, 0.6)
    qb = pe.qaly(1.5, 1.0, 0.8, 0.6)
    assert (qa, qb) == (approx(1.4), approx(1.8))
    assert pe.icer(1_800_000, qb, 1_200_000, qa)["icer"] == approx(1_500_000)


def test_qaly_rejects_bad_utility():
    with pytest.raises(ValueError):
        pe.qaly(1, 1, 1.2, 0.5)


def test_budget_impact_example():
    r = pe.budget_impact(1000, 0.2, 300_000)
    assert r == {"patients_on_new": 200, "extra_budget_rub": 60_000_000}


def test_ltv():
    assert pe.ltv([1, 0.8, 0.6], 1, 50_000) == approx(120_000)


# --- кейс 4: пациенто-циклы 100 → 240 ---
def test_patient_cycles_case4():
    assert pe.patient_cycles(100, [1, 0.8, 0.6]) == approx(240)


@pytest.mark.parametrize("cont", [[0.9, 0.8], [1, 0.5, 0.7]])
def test_patient_cycles_validation(cont):
    with pytest.raises(ValueError):
        pe.patient_cycles(100, cont)


def test_quick_cost():
    assert pe.quick_cost_per_patient(100_000, 6.3) == approx(630_000)


# --- Андрей: режимы 300/400 мг × 2 за 28 дней ---
@pytest.mark.parametrize("mg,units,u28", [(300, 16800, 168), (400, 22400, 224)])
def test_regimen_28d(mg, units, u28):
    assert pe.regimen_28d(mg, 2, 100) == {"mg_28d": units, "units_28d": u28}


def test_indivisible_dose_stops_at_mg():
    assert pe.dose_units(250, 100) is None
    assert pe.regimen_28d(250, 2, 100)["units_28d"] is None


# --- Андрей: архив v0.5: 2000 × 50% × 15% = 150 стартов → 712,5 пациенто-мес → 64,125 млн ₽ ---
def archive_inputs(**kw):
    base = dict(
        annual_new_entries=2000,
        access_share=0.5,
        uptake_share=0.15,
        months_on_therapy=6,
        launch_year=2028,
        launch_month=1,
        conventional_price_per_patient_month=90_000,
    )
    base.update(kw)
    return DemandInputs(**base)


def test_archive_v05_first_year():
    r = pe.demand(archive_inputs())
    y = r["years"][0]
    assert y["new"] == approx(150)
    assert y["patient_months"] == approx(712.5)
    assert r["conventional"][0]["revenue_rub"] == approx(64_125_000)


def test_archive_alternative_price_70k():
    r = pe.demand(archive_inputs(conventional_price_per_patient_month=70_000))
    assert r["conventional"][0]["revenue_rub"] == approx(712.5 * 70_000)


def test_july_start_only_counts_july_to_december():
    r = pe.demand(archive_inputs(launch_month=7))
    assert all(m["new"] == 0 for m in r["months"][:6])
    # 12,5 стартов/мес × (6+5+4+3+2+1) мес = 262,5
    assert r["years"][0]["patient_months"] == approx(262.5)


def test_steady_state_second_year():
    r = pe.demand(archive_inputs(horizon_years=2))
    assert r["years"][1]["patient_months"] == approx(150 * 6)
    assert r["months"][12]["continuing"] == approx(12.5 * 5)


def test_missing_inputs_flagged_not_invented():
    r = pe.demand(DemandInputs(None, None, None, None, launch_year=2028))
    assert r["missing"] == ["IN01", "IN02", "IN03", "IN04"]
    assert r["monthly_starts"] is None
    assert all(m["packs"] is None for m in r["months"])
    assert not any(r["readiness"].values())


def test_physical_packs_with_carryover():
    # 1 пациент/мес, 300 мг×2, 100 мг/ед → 6 ед/сут; упаковка 60 ед = 10 дней
    inp = DemandInputs(
        annual_new_entries=12,
        access_share=1,
        uptake_share=1,
        months_on_therapy=1,
        launch_year=2027,
        launch_month=1,
        mg_per_dose=300,
        doses_per_day=2,
        mg_per_unit=100,
        units_per_pack=60,
        net_price_per_pack=1000,
    )
    r = pe.demand(inp)
    jan, feb = r["months"][0], r["months"][1]
    assert jan["units"] == approx(31 * 6) and jan["packs"] == 4  # ceil(186/60)
    assert feb["packs"] == 3  # 168/60 → ceil = 3
    assert feb["revenue_rub"] == 3000
    assert r["readiness"] == {k: True for k in r["readiness"]}


def test_carryover_between_months_of_one_course():
    # 2 мес. курса: накопл. 31+28=59 дней ×6 = 354 ед → ceil(5.9)=6 уп, янв 4 → фев 2 новых
    inp = DemandInputs(
        annual_new_entries=12,
        access_share=1,
        uptake_share=1,
        months_on_therapy=2,
        launch_year=2027,
        launch_month=1,
        mg_per_dose=300,
        doses_per_day=2,
        mg_per_unit=100,
        units_per_pack=60,
    )
    r = pe.demand(inp)
    # февраль: пациент января (2 новых уп) + пациент февраля (3 уп)
    assert r["months"][1]["packs"] == 5
    assert r["months"][1]["revenue_rub"] is None  # цены нет — выручка не придумывается


def test_leap_year_days():
    inp = archive_inputs(launch_year=2028)
    assert pe.demand(inp)["months"][1]["days"] == 29


def test_bad_launch_month():
    with pytest.raises(ValueError):
        pe.demand(archive_inputs(launch_month=13))


# --- «Порог сделки»: условные упаковки на единицу годового потока и дисконт 16% ---
THRESHOLD_KW = dict(
    access_share=0.5,
    uptake_share=0.15,
    months_on_therapy=6,
    launch_year=2028,
    launch_month=1,
    years=list(range(2026, 2034)),
    rate=0.16,
    valuation=date(2025, 6, 30),
)


def test_units_per_unit_flow_matches_andrey():
    rows = pe.units_per_unit_flow(0.5, 0.15, 6, 2028, 1, list(range(2026, 2034)))
    units = [round(r["units"], 5) for r in rows]
    assert units == [0, 0, 0.35625, 0.45, 0.45, 0.45, 0.45, 0.45]


def test_discounted_units_match_andrey():
    r = pe.license_threshold(
        **THRESHOLD_KW, margin_per_unit_rub=50_000, pv_fixed_costs_rub=50_000_000
    )
    by_year = {x["year"]: x["pv_units"] for x in r["rows"]}
    assert by_year[2028] == approx(0.211910224081472, rel=1e-9)
    assert by_year[2029] == approx(0.230755234934453, rel=1e-9)
    assert by_year[2033] == approx(0.127444062043616, rel=1e-9)
    assert r["pv_units_per_unit_flow"] == approx(1.08836028958366, rel=1e-9)


def test_threshold_and_npv_consistent():
    kw = THRESHOLD_KW | dict(margin_per_unit_rub=40_000, pv_fixed_costs_rub=64_000_000)
    r = pe.license_threshold(**kw)
    assert pe.npv_for_flow(r["threshold_flow"], **kw) == approx(0, abs=1e-3)
    assert pe.npv_for_flow(r["threshold_flow"] * 1.1, **kw) > 0


def test_threshold_undefined_for_nonpositive_margin():
    r = pe.license_threshold(**THRESHOLD_KW, margin_per_unit_rub=0, pv_fixed_costs_rub=1)
    assert r["threshold_flow"] is None and r["note"]


def test_lower_price_raises_threshold():
    hi = pe.license_threshold(**THRESHOLD_KW, margin_per_unit_rub=50_000, pv_fixed_costs_rub=9e7)
    lo = pe.license_threshold(**THRESHOLD_KW, margin_per_unit_rub=30_000, pv_fixed_costs_rub=9e7)
    assert lo["threshold_flow"] > hi["threshold_flow"]


def test_later_launch_raises_threshold():
    a = pe.license_threshold(**THRESHOLD_KW, margin_per_unit_rub=5e4, pv_fixed_costs_rub=9e7)
    b = pe.license_threshold(
        **(THRESHOLD_KW | {"launch_year": 2030}), margin_per_unit_rub=5e4, pv_fixed_costs_rub=9e7
    )
    assert b["threshold_flow"] > a["threshold_flow"]


# --- «Сценарий лицензии» v0.5 целиком (контрольные значения книги Андрея) ---
def test_license_base_matches_andrey():
    r = pe.license_deal(pe.license_params("base"))
    assert r["launch_year_revenue_mrub"] == approx(64.125)
    assert r["margin_share"] == approx(0.491111111111111)
    assert r["pv_units"] == approx(2176.72057916731, rel=1e-9)
    assert r["pv_fixed_mrub"] == approx(15.255015173682, rel=1e-9)
    assert r["max_upfront_mrub"] == approx(68.9560344255132, rel=1e-9)
    assert r["contribution_after_upfront_mrub"] == approx(16.9560344255132, rel=1e-9)
    assert r["breakeven_price_rub"] == approx(81148.0503641611, rel=1e-9)
    assert r["threshold_flow_ceil"] == 1648
    assert r["next_step"] == "Запросить права и условия"


def test_license_price_70k_changes_sign():
    r = pe.license_deal(pe.license_params("base", net_price_rub=70000))
    assert r["launch_year_revenue_mrub"] == approx(49.875)
    assert r["max_upfront_mrub"] == approx(30.6457522321685, rel=1e-9)
    assert r["contribution_after_upfront_mrub"] == approx(-21.3542477678315, rel=1e-9)
    assert r["threshold_flow_ceil"] == 2738
    assert r["next_step"] == "Пересмотреть условия"


def test_license_yearly_plan_matches_andrey():
    r = pe.license_deal(pe.license_params("base"))
    units = [round(x["units"], 3) for x in r["rows"]]
    assert units == [0, 0, 712.5, 900, 900, 900, 900, 900]
    assert r["rows"][0]["df"] == approx(0.800410940418327, rel=1e-12)
    assert r["rows"][2]["unit_contribution_mrub"] == approx(31.4925)


def test_license_scenarios_order():
    res = {
        s: pe.license_deal(pe.license_params(s))["contribution_after_upfront_mrub"]
        for s in pe.LICENSE_SCENARIOS
    }
    assert res["low"] < res["base"] < res["high"]


def test_license_later_launch_reduces_contribution():
    a = pe.license_deal(pe.license_params("base"))
    b = pe.license_deal(pe.license_params("base", launch_year=2030))
    assert b["contribution_after_upfront_mrub"] < a["contribution_after_upfront_mrub"]
    assert b["threshold_flow"] > a["threshold_flow"]


def test_license_higher_uptake_increases_contribution():
    a = pe.license_deal(pe.license_params("base"))
    b = pe.license_deal(pe.license_params("base", uptake_share=0.25))
    assert b["contribution_after_upfront_mrub"] > a["contribution_after_upfront_mrub"]


def test_license_invalid_input_closes_calculation():
    r = pe.license_deal(pe.license_params("base", access_share=1.5))
    assert r["ok"] is False and r["errors"]


def test_license_negative_margin_no_threshold():
    r = pe.license_deal(pe.license_params("base", net_price_rub=30000))
    assert r["margin_per_unit_rub"] < 0 and r["threshold_flow"] is None
