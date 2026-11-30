"""Интервальная шкала 0–100 для очереди экспертизы (методика команды, Izvarino_Master v0.7,
листы «Шкала 0–100» и «Конструкция скоринга»).

- Шесть доменов с весами из 100: клиника 20, доступ в РФ 15, конкуренты 10, экономика 25,
  права 15, исполнение 15.
- Каждый домен оценивается от 0 до 4. Если известен только коридор, хранятся обе границы
  [lo, hi]. Если данных нет, домен даёт от 0 до полного веса, а в покрытие идёт нулём.
- Вклад домена = вес × оценка / 4; S_min = Σ w·lo/4, S_max = Σ w·hi/4.
- Подтверждённый ноль в клинике, правах или исполнении — стоп именно этого маршрута.
- Пороги очереди 40 и 65. Если интервал пересекает порог, действие — «уточнить решающий факт»,
  а не середина интервала (середина не заменяет данные).
- Денежная шкала: вклад при успехе (млн ₽) переводится в 0–4 линейно между порогами
  0 и 50 млн ₽ с насыщением на концах.

Балл ранжирует очередь экспертизы. Это не вероятность успеха и не оценка выгоды сделки.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DOMAINS = ("clinical", "access", "competition", "economics", "rights", "execution")
DOMAIN_LABELS = {
    "clinical": "Клиника",
    "access": "Доступ в РФ",
    "competition": "Конкуренты",
    "economics": "Экономика",
    "rights": "Права",
    "execution": "Исполнение",
}
DEFAULT_WEIGHTS = {
    "clinical": 20,
    "access": 15,
    "competition": 10,
    "economics": 25,
    "rights": 15,
    "execution": 15,
}
STOP_DOMAINS = ("clinical", "rights", "execution")
LOW_THRESHOLD = 40.0
HIGH_THRESHOLD = 65.0
MIN_COVERAGE_PCT = 50.0
MONEY_LOW_MRUB = 0.0
MONEY_HIGH_MRUB = 50.0
WEIGHTS_VERSION = "Izvarino_Master v0.7 · 20/15/10/25/15/15 · пороги 40/65"

QUEUE_ACTIONS = {
    "stop": "Стоп маршрута",
    "check": "Проверить ограничение",
    "clarify": "Уточнить решающий факт",
    "deepen": "Углубить разбор",
    "watch": "Наблюдать",
    "defer": "Отложить",
}


@dataclass
class DomainScore:
    lo: float | None = None
    hi: float | None = None
    basis: str = "missing"  # fact | proxy | manual | missing
    why: str = ""

    def __post_init__(self):
        if self.lo is not None and self.hi is None:
            self.hi = self.lo
        if self.hi is not None and self.lo is None:
            self.lo = 0.0
        for v in (self.lo, self.hi):
            if v is not None and not 0 <= v <= 4:
                raise ValueError(f"Оценка домена вне 0–4: {v}")
        if self.lo is not None and self.lo > self.hi:
            raise ValueError(f"Нижняя граница {self.lo} больше верхней {self.hi}")

    @property
    def known(self) -> bool:
        return self.lo is not None


@dataclass
class ScaleResult:
    s_min: float
    s_max: float
    coverage_pct: float
    admission: str  # Пройдено | Проверить | Стоп
    action_key: str
    action: str
    contributions: dict = field(default_factory=dict)
    stops: list = field(default_factory=list)
    # Доля шкалы, на которую данные сузили диапазон: 100 — все домены точные, 0 — ничего
    # не известно. Это не вероятность успеха и не уверенность в выводе.
    informative_pct: float = 0.0

    @property
    def midpoint(self) -> float:
        return round((self.s_min + self.s_max) / 2, 2)

    def to_dict(self) -> dict:
        return {
            "s_min": self.s_min,
            "s_max": self.s_max,
            "midpoint": self.midpoint,
            "coverage_pct": self.coverage_pct,
            "informative_pct": self.informative_pct,
            "admission": self.admission,
            "action_key": self.action_key,
            "action": self.action,
            "contributions": self.contributions,
            "stops": self.stops,
            "weights_version": WEIGHTS_VERSION,
            "note": "Шкала ранжирует очередь экспертизы. Это не вероятность успеха.",
        }


def validate_weights(weights: dict) -> dict:
    missing = set(DOMAINS) - set(weights)
    if missing:
        raise ValueError(f"Нет весов для доменов: {sorted(missing)}")
    if any(weights[d] < 0 for d in DOMAINS):
        raise ValueError("Вес не может быть отрицательным")
    total = sum(weights[d] for d in DOMAINS)
    if abs(total - 100) > 1e-9:
        raise ValueError(f"Сумма весов должна быть 100, сейчас {total}")
    return {d: float(weights[d]) for d in DOMAINS}


def evaluate(
    scores: dict,
    weights: dict | None = None,
    thresholds: tuple[float, float] = (LOW_THRESHOLD, HIGH_THRESHOLD),
) -> ScaleResult:
    """scores: {domain: DomainScore | (lo, hi) | число | None}."""
    w = validate_weights(weights or DEFAULT_WEIGHTS)
    low, high = thresholds
    norm = {d: _as_domain(scores.get(d)) for d in DOMAINS}
    s_min = s_max = coverage = informative = 0.0
    contributions = {}
    for d in DOMAINS:
        ds = norm[d]
        if ds.known:
            lo_c, hi_c = w[d] * ds.lo / 4, w[d] * ds.hi / 4
            # Коридор во всю шкалу [0, 4] ничего не сужает: в покрытие он не идёт (R05).
            if ds.hi - ds.lo < 4:
                coverage += w[d]
            informative += w[d] * (1 - (ds.hi - ds.lo) / 4)
        else:
            lo_c, hi_c = 0.0, w[d]
        s_min += lo_c
        s_max += hi_c
        contributions[d] = {
            "label": DOMAIN_LABELS[d],
            "weight": w[d],
            "lo": ds.lo,
            "hi": ds.hi,
            "from": round(lo_c, 2),
            "to": round(hi_c, 2),
            "basis": ds.basis,
            "why": ds.why,
        }
    # Покрытие = сумма весов блоков, по которым есть оценка или обоснованный коридор.
    stops = [
        DOMAIN_LABELS[d] for d in STOP_DOMAINS if norm[d].known and norm[d].hi == 0 and w[d] > 0
    ]
    s_min, s_max = round(s_min, 2), round(s_max, 2)
    if stops or (s_max == 0 and coverage == 100):
        admission, key = "Стоп", "stop"
    elif coverage < MIN_COVERAGE_PCT:
        admission, key = "Проверить", "check"
    else:
        admission = "Пройдено"
        if s_min >= high:
            key = "deepen"
        elif s_max < low:
            key = "defer"
        elif s_min < low <= s_max or s_min < high <= s_max:
            key = "clarify"
        else:
            key = "watch"
    return ScaleResult(
        s_min,
        s_max,
        round(coverage, 2),
        admission,
        key,
        QUEUE_ACTIONS[key],
        contributions,
        stops,
        round(informative, 2),
    )


def money_to_score(
    contribution_mrub: float, low: float = MONEY_LOW_MRUB, high: float = MONEY_HIGH_MRUB
) -> float:
    """Денежный вклад маршрута → оценка 0–4 с насыщением (0/12,5/25/37,5/50 → 0/1/2/3/4)."""
    if high <= low:
        raise ValueError("Верхний денежный порог должен быть больше нижнего")
    u = (contribution_mrub - low) / (high - low)
    return round(4 * max(0.0, min(1.0, u)), 4)


def _as_domain(v) -> DomainScore:
    if v is None:
        return DomainScore()
    if isinstance(v, DomainScore):
        return v
    if isinstance(v, dict):
        return DomainScore(v.get("lo"), v.get("hi"), v.get("basis", "manual"), v.get("why", ""))
    if isinstance(v, (tuple, list)):
        lo, hi = v
        return DomainScore(lo, hi, "manual")
    return DomainScore(float(v), float(v), "manual")
