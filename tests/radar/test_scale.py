"""Шкала 0–100: контрольные профили с листа «Шкала 0–100» (Izvarino_Master v0.7)."""

import pytest

from app.radar import scale
from app.radar.scale import DomainScore, evaluate, money_to_score

D = scale.DOMAINS


def profile(*vals):
    return dict(zip(D, vals, strict=True))


# (профиль, S_min, S_max, покрытие %, допуск, действие) — ровно как в книге Андрея
CASES = [
    ("Все минимумы", profile(0, 0, 0, 0, 0, 0), 0, 0, 100, "Стоп", "Стоп маршрута"),
    ("Все на среднем уровне", profile(2, 2, 2, 2, 2, 2), 50, 50, 100, "Пройдено", "Наблюдать"),
    ("Сильная клиника", profile(4, 1, 2, 1, 2, 2), 50, 50, 100, "Пройдено", "Наблюдать"),
    ("Сильнее экономика", profile(1, 2, 3, 3, 1, 2), 50, 50, 100, "Пройдено", "Наблюдать"),
    (
        "Все верхние ориентиры",
        profile(4, 4, 4, 4, 4, 4),
        100,
        100,
        100,
        "Пройдено",
        "Углубить разбор",
    ),
    (
        "Неизвестна экономика",
        profile(2, 2, 2, None, 2, 2),
        37.5,
        62.5,
        75,
        "Пройдено",
        "Уточнить решающий факт",
    ),
    ("Нет права на действие", profile(4, 4, 4, 4, 0, 4), 85, 85, 100, "Стоп", "Стоп маршрута"),
    (
        "BMS-986365 · лицензия",
        profile((1, 2), None, None, None, None, None),
        5,
        90,
        20,
        "Проверить",
        "Проверить ограничение",
    ),
]


@pytest.mark.parametrize("name,scores,smin,smax,cov,adm,action", CASES, ids=[c[0] for c in CASES])
def test_reference_profiles(name, scores, smin, smax, cov, adm, action):
    r = evaluate(scores)
    assert (r.s_min, r.s_max, r.coverage_pct) == (smin, smax, cov)
    assert r.admission == adm
    assert r.action == action


def test_contribution_is_weight_times_score_over_4():
    r = evaluate(profile(4, 0, 0, 0, 0, 0) | {"rights": 1, "execution": 1})
    assert r.contributions["clinical"]["from"] == 20
    assert r.contributions["rights"]["from"] == 3.75


def test_missing_domain_spans_zero_to_full_weight():
    r = evaluate({d: 2 for d in D if d != "economics"})
    assert r.contributions["economics"]["from"] == 0
    assert r.contributions["economics"]["to"] == 25


def test_interval_never_inverted_and_bounded():
    for lo in range(5):
        for hi in range(lo, 5):
            r = evaluate({d: (lo, hi) for d in D})
            assert 0 <= r.s_min <= r.s_max <= 100


def test_more_information_narrows_interval():
    wide = evaluate({"clinical": (1, 2)})
    narrow = evaluate({"clinical": (1, 2), "access": 2, "rights": 3})
    assert narrow.s_min >= wide.s_min and narrow.s_max <= wide.s_max


def test_defer_when_whole_interval_below_low_threshold():
    r = evaluate(profile(1, 1, 1, 1, 1, 1))
    assert (r.s_min, r.action) == (25, "Отложить")


def test_clarify_when_interval_crosses_high_threshold():
    r = evaluate(profile(3, 3, 3, (0, 4), 3, 3))  # 56,25 – 81,25
    assert r.s_min < 65 <= r.s_max
    assert r.action == "Уточнить решающий факт"


def test_stop_only_for_confirmed_zero_not_for_interval_with_zero():
    assert evaluate(profile(4, 4, 4, 4, (0, 2), 4)).admission == "Пройдено"
    assert evaluate(profile(4, 4, 4, 4, 0, 4)).admission == "Стоп"


def test_zero_access_or_economics_is_not_a_route_stop():
    r = evaluate(profile(4, 0, 4, 0, 4, 4))
    assert r.admission == "Пройдено" and r.s_min == 60


def test_weights_must_sum_to_100():
    with pytest.raises(ValueError):
        evaluate(profile(2, 2, 2, 2, 2, 2), weights={d: 10 for d in D})


def test_custom_weights_change_score():
    w = {
        "clinical": 40,
        "access": 10,
        "competition": 10,
        "economics": 20,
        "rights": 10,
        "execution": 10,
    }
    assert evaluate(profile(4, 0, 0, 0, 0 + 2, 4), w).s_min == 40 + 5 + 10


@pytest.mark.parametrize("bad", [(-1, 2), (3, 2), (0, 5)])
def test_invalid_domain_scores_rejected(bad):
    with pytest.raises(ValueError):
        DomainScore(*bad)


@pytest.mark.parametrize(
    "mrub,expected", [(0, 0), (12.5, 1), (25, 2), (37.5, 3), (50, 4), (-10, 0), (80, 4)]
)
def test_money_scale(mrub, expected):
    assert money_to_score(mrub) == expected


def test_money_scale_example_row():
    # «Проверка денежной шкалы»: 25 млн ₽ → балл 2 → вклад в 100 = 12,5
    s = money_to_score(25)
    assert evaluate({"economics": s}).contributions["economics"]["from"] == 12.5


def test_dict_form_and_midpoint():
    r = evaluate({"clinical": {"lo": 1, "hi": 3, "basis": "proxy", "why": "фаза"}})
    assert r.contributions["clinical"]["basis"] == "proxy"
    assert r.midpoint == (r.s_min + r.s_max) / 2
    assert set(r.to_dict()) >= {"s_min", "s_max", "coverage_pct", "action", "contributions"}
