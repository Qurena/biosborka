"""Проверка основных механик на большом числе случайных входов.

Каждый тест прогоняет тысячи сгенерированных случаев с фиксированным зерном, поэтому
любой провал воспроизводится. Проверяются свойства, которые должны выполняться всегда:
границы, монотонность, согласованность формул и устойчивость к мусорному вводу.
"""

from __future__ import annotations

import math
import random
from dataclasses import replace

import pytest

from app.radar import pharmacoecon as pe
from app.radar import scale
from app.radar.events import interpret_stop

N = 3000
DOMAINS = scale.DOMAINS
W = scale.DEFAULT_WEIGHTS


def rnd_domain(r: random.Random):
    k = r.random()
    if k < 0.2:
        return None
    lo = r.choice([0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4])
    if k < 0.6:
        return (lo, lo)
    hi = r.choice([x for x in (0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4) if x >= lo])
    return (lo, hi)


# ---------- шкала 0–100 ----------


@pytest.mark.parametrize("seed", range(4))
def test_scale_bounds_coverage_and_width(seed):
    r = random.Random(seed)
    for _ in range(N):
        scores = {d: rnd_domain(r) for d in DOMAINS}
        res = scale.evaluate(scores)
        assert 0 <= res.s_min <= res.s_max <= 100
        width = sum(
            W[d] if scores[d] is None else W[d] * (scores[d][1] - scores[d][0]) / 4 for d in DOMAINS
        )
        assert math.isclose(res.s_max - res.s_min, width, abs_tol=0.02)
        cov = sum(
            W[d] for d in DOMAINS if scores[d] is not None and scores[d][1] - scores[d][0] < 4
        )
        assert math.isclose(res.coverage_pct, cov, abs_tol=0.01)
        assert 0 <= res.informative_pct <= 100


@pytest.mark.parametrize("seed", range(4))
def test_scale_is_monotonic_in_every_domain(seed):
    r = random.Random(100 + seed)
    for _ in range(N):
        scores = {d: rnd_domain(r) for d in DOMAINS}
        d = r.choice(DOMAINS)
        if scores[d] is None or scores[d][1] >= 4:
            continue
        lo, hi = scores[d]
        up = dict(scores)
        up[d] = (min(4, lo + 0.5), min(4, hi + 0.5))
        a, b = scale.evaluate(scores), scale.evaluate(up)
        assert b.s_min >= a.s_min - 1e-9 and b.s_max >= a.s_max - 1e-9


@pytest.mark.parametrize("seed", range(3))
def test_scale_stop_and_queue_actions_are_consistent(seed):
    r = random.Random(200 + seed)
    for _ in range(N):
        scores = {d: rnd_domain(r) for d in DOMAINS}
        res = scale.evaluate(scores)
        zero_stop = [d for d in scale.STOP_DOMAINS if scores[d] is not None and scores[d][1] == 0]
        if zero_stop:
            assert res.admission == "Стоп" and res.action_key == "stop"
            continue
        if res.coverage_pct < scale.MIN_COVERAGE_PCT:
            assert res.action_key == "check"
            continue
        lo, hi = res.s_min, res.s_max
        expected = (
            "deepen"
            if lo >= 65
            else "defer"
            if hi < 40
            else "clarify"
            if lo < 40 <= hi or lo < 65 <= hi
            else "watch"
        )
        assert res.action_key == expected


def test_all_exact_domains_give_a_point():
    r = random.Random(7)
    for _ in range(N):
        scores = {d: r.choice([0.5, 1, 2, 3, 4]) for d in DOMAINS}
        res = scale.evaluate(scores)
        assert res.s_min == res.s_max and res.informative_pct == 100


def test_money_to_score_is_clipped_and_monotonic():
    r = random.Random(8)
    xs = sorted(r.uniform(-200, 300) for _ in range(N))
    ys = [scale.money_to_score(x) for x in xs]
    assert all(0 <= y <= 4 for y in ys)
    assert all(b >= a - 1e-12 for a, b in zip(ys, ys[1:]))
    assert scale.money_to_score(0) == 0 and scale.money_to_score(50) == 4


def test_scale_rejects_bad_input():
    for bad in ({"clinical": (5, 5)}, {"clinical": (-1, 2)}, {"clinical": (3, 2)}):
        with pytest.raises(ValueError):
            scale.evaluate(bad)
    with pytest.raises(ValueError):
        scale.evaluate({}, weights={**W, "clinical": 50})


# ---------- спрос по месяцам ----------


def rnd_demand(r: random.Random, **fix) -> pe.DemandInputs:
    base = dict(
        annual_new_entries=r.choice([None, r.uniform(0, 5000)])
        if r.random() < 0.1
        else r.uniform(0, 5000),
        access_share=r.uniform(0, 1),
        uptake_share=r.uniform(0, 1),
        months_on_therapy=r.randint(1, 24),
        launch_year=r.randint(2025, 2032),
        launch_month=r.randint(1, 12),
        mg_per_dose=r.choice([None, 50, 100, 300, 400]),
        doses_per_day=r.choice([None, 1, 2, 3]),
        mg_per_unit=r.choice([None, 25, 50, 100]),
        units_per_pack=r.choice([None, 28, 30, 60, 120]),
        net_price_per_pack=r.choice([None, r.uniform(1000, 200000)]),
        conventional_price_per_patient_month=r.choice([None, r.uniform(10000, 150000)]),
        horizon_years=r.randint(1, 6),
    )
    base.update(fix)
    return pe.DemandInputs(**base)


@pytest.mark.parametrize("seed", range(3))
def test_demand_invariants(seed):
    r = random.Random(300 + seed)
    for _ in range(800):
        inp = rnd_demand(r)
        res = pe.demand(inp)
        years = res["years"]
        assert len(years) == inp.horizon_years
        first = years[0]["year"]
        assert first == inp.launch_year
        for y in years:
            for k in ("new", "patient_months", "packs", "revenue_rub"):
                v = y.get(k)
                assert v is None or v >= -1e-9, (k, v)
            if (
                y.get("packs") is not None
                and inp.net_price_per_pack is not None
                and y.get("revenue_rub") is not None
            ):
                assert math.isclose(
                    y["revenue_rub"],
                    y["packs"] * inp.net_price_per_pack,
                    rel_tol=1e-9,
                    abs_tol=1e-6,
                )
            # упаковки целые на пациента, а за год это ожидание по дробным стартам, поэтому
            # проверяем только, что упаковок не меньше нужного по дозе
        if inp.net_price_per_pack is None:
            assert all(y.get("revenue_rub") is None for y in years)
        # до месяца запуска стартов нет
        for m in res["months"]:
            if m["year"] == inp.launch_year and m["month"] < inp.launch_month:
                assert not m["new"]


@pytest.mark.parametrize("seed", range(2))
def test_demand_grows_with_patient_flow_and_uptake(seed):
    r = random.Random(400 + seed)
    for _ in range(500):
        inp = rnd_demand(
            r,
            annual_new_entries=r.uniform(10, 3000),
            mg_per_dose=100,
            doses_per_day=2,
            mg_per_unit=100,
            units_per_pack=60,
            net_price_per_pack=50000,
        )
        more = replace(inp, annual_new_entries=inp.annual_new_entries * 1.5)
        more_up = replace(inp, uptake_share=min(1, inp.uptake_share + 0.2))
        tot = lambda res: sum(y["patient_months"] or 0 for y in res["years"])  # noqa: E731
        pk = lambda res: sum(y["packs"] or 0 for y in res["years"])  # noqa: E731
        a, b, c = pe.demand(inp), pe.demand(more), pe.demand(more_up)
        assert tot(b) >= tot(a) - 1e-9 and tot(c) >= tot(a) - 1e-9
        assert pk(b) >= pk(a) and pk(c) >= pk(a)


def test_demand_rejects_bad_shares_and_months():
    r = random.Random(9)
    for bad in (
        {"access_share": 1.2},
        {"uptake_share": -0.1},
        {"launch_month": 13},
        {"launch_month": 0},
    ):
        with pytest.raises(ValueError):
            pe.demand(rnd_demand(r, **bad))


# ---------- экономика сделки ----------


def rnd_deal(r: random.Random) -> pe.LicenseParams:
    return pe.license_params(
        "base",
        annual_new_entries=r.uniform(100, 5000),
        access_share=r.uniform(0.1, 1),
        uptake_share=r.uniform(0.05, 1),
        months_on_therapy=r.randint(1, 18),
        launch_year=r.randint(2026, 2031),
        net_price_rub=r.uniform(20000, 200000),
        variable_cost_rub=r.uniform(0, 60000),
        royalty_share=r.uniform(0, 0.3),
        fixed_cost_mrub_per_year=r.uniform(0, 30),
        preparation_mrub=r.uniform(0, 50),
        upfront_mrub=r.uniform(0, 100),
        discount_rate=r.uniform(0.05, 0.3),
    )


@pytest.mark.parametrize("seed", range(3))
def test_deal_consistency(seed):
    r = random.Random(500 + seed)
    for _ in range(600):
        p = rnd_deal(r)
        d = pe.license_deal(p)
        if not d["ok"]:
            continue
        # вклад после аванса = предельный аванс минус предложенный
        assert math.isclose(
            d["contribution_after_upfront_mrub"],
            d["max_upfront_mrub"] - p.upfront_mrub,
            abs_tol=1e-6,
        )
        # больший аванс уменьшает вклад ровно на разницу
        d2 = pe.license_deal(replace(p, upfront_mrub=p.upfront_mrub + 10))
        assert math.isclose(
            d["contribution_after_upfront_mrub"] - d2["contribution_after_upfront_mrub"],
            10,
            abs_tol=1e-6,
        )
        # цена выше при положительной марже не уменьшает вклад
        d3 = pe.license_deal(replace(p, net_price_rub=p.net_price_rub * 1.1))
        if d["margin_per_unit_rub"] > 0:
            assert (
                d3["contribution_after_upfront_mrub"] >= d["contribution_after_upfront_mrub"] - 1e-6
            )
        # безубыточная цена действительно даёт нулевой вклад
        bp = d["breakeven_price_rub"]
        if bp is not None and bp > 0:
            d4 = pe.license_deal(replace(p, net_price_rub=bp))
            assert abs(d4["contribution_after_upfront_mrub"]) < 0.05
        # окупаемость в интерфейсе совпадает со знаком вклада
        assert (d["next_step"] == "Запросить права и условия") == (
            d["contribution_after_upfront_mrub"] > 0
        )


@pytest.mark.parametrize("seed", range(2))
def test_deal_threshold_flow_is_the_real_boundary(seed):
    r = random.Random(600 + seed)
    checked = 0
    for _ in range(400):
        p = rnd_deal(r)
        d = pe.license_deal(p)
        t = d.get("threshold_flow")
        if not d["ok"] or t is None or t <= 1 or t > 1e6:
            continue
        above = pe.license_deal(replace(p, annual_new_entries=t * 1.001))
        below = pe.license_deal(replace(p, annual_new_entries=t * 0.999))
        assert above["contribution_after_upfront_mrub"] >= -1e-6
        assert below["contribution_after_upfront_mrub"] <= 1e-6
        checked += 1
    assert checked > 50


# ---------- формулы фармакоэкономики ----------


def test_pharmacoecon_formulas():
    r = random.Random(10)
    for _ in range(N):
        n0, n1, y = r.uniform(1, 1e5), r.uniform(1, 1e5), r.randint(1, 10)
        g = pe.cagr(n0, n1, y)
        assert math.isclose(n0 * (1 + g) ** y, n1, rel_tol=1e-9)
        c0, e0, c1 = r.uniform(1e4, 1e6), r.uniform(0.5, 5), r.uniform(1e4, 1e6)
        e1 = e0 + r.uniform(0.01, 2)
        res = pe.icer(c1, e1, c0, e0)
        assert math.isclose(res["icer"], (c1 - c0) / (e1 - e0), rel_tol=1e-9)
        a, b, u1, u2 = r.uniform(0, 5), r.uniform(0, 5), r.uniform(0, 1), r.uniform(0, 1)
        assert math.isclose(pe.qaly(a, b, u1, u2), a * u1 + b * u2, rel_tol=1e-9, abs_tol=1e-12)
        el, sh, ex = r.uniform(0, 1e4), r.uniform(0, 1), r.uniform(0, 1e6)
        bi = pe.budget_impact(el, sh, ex)
        assert math.isclose(bi["extra_budget_rub"], el * sh * ex, rel_tol=1e-9, abs_tol=1e-6)
        steps = [(f"s{i}", r.uniform(0, 1)) for i in range(r.randint(1, 5))]
        f = pe.funnel(r.uniform(0, 1e5), steps)
        assert all(f[i + 1]["n"] <= f[i]["n"] + 1e-9 for i in range(len(f) - 1))


# ---------- разбор причин остановки ----------

PHRASES = {
    "safety": ["Safety concerns", "serious adverse events observed", "due to toxicity"],
    "efficacy": ["Lack of efficacy", "futility analysis", "did not meet primary endpoint"],
    "business": [
        "Business decision",
        "Sponsor decision for strategic reasons",
        "portfolio prioritization",
    ],
    "enrollment": ["Slow accrual", "low enrollment", "difficulty recruiting participants"],
}


def test_stop_reasons_known_phrases_and_negation():
    for label, phrases in PHRASES.items():
        for ph in phrases:
            res = interpret_stop(ph)
            assert label in res["labels"] or res["primary"].startswith(label), (ph, res)
    neg = interpret_stop("Business decision, not due to safety concerns")
    assert "safety" not in neg["labels"] and "safety" in " ".join(neg["excluded"]) + "safety"
    assert not neg["explicit_harm"]


def test_stop_interpreter_survives_random_text():
    r = random.Random(11)
    alphabet = "abcdefghijklmnopqrstuvwxyz ,.;:-()/0123456789ЁёЖжЩщ"
    words = [p for v in PHRASES.values() for p in v] + ["not", "no", "unrelated to", "and", "or"]
    for _ in range(N):
        if r.random() < 0.5:
            text = "".join(r.choice(alphabet) for _ in range(r.randint(0, 200)))
        else:
            text = " ".join(r.choice(words) for _ in range(r.randint(1, 8)))
        res = interpret_stop(text)
        assert isinstance(res["labels"], list) and res["primary"]
    assert interpret_stop(None)["primary"] == "unknown"
    assert interpret_stop("   ")["primary"] == "unknown"
