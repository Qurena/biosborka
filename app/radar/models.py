"""Контракты данных радара. Всё сериализуется в JSON (срезы хранятся файлами и в API)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Типы событий — разделы выпуска из кейса: I фаза, II фаза, регистрация (+ остановки).
EVENT_TYPES = {
    "trial_registered": "Новый протокол (регистрация исследования)",
    "enrollment_started": "Начало набора",
    "results_posted": "Опубликованы результаты",
    "primary_completion": "Завершён сбор первичной конечной точки",
    "trial_stopped": "Исследование остановлено / прекращено",
    "approval": "Одобрение (новый препарат)",
    "new_indication": "Новое показание",
    "submission": "Подача / принятие заявки",
    "rejection": "Отказ / CRL / отзыв",
}

# safety — вред назван прямо; safety_unclear — безопасность упомянута без названного вреда;
# sponsor_decision — решение спонсора без мотива; interim — анализ без названного итога;
# positive — цель достигнута досрочно. Остановка не говорит о доступности прав (R02).
STOP_REASONS = (
    "safety",
    "safety_unclear",
    "efficacy",
    "positive",
    "business",
    "enrollment",
    "interim",
    "sponsor_decision",
    "completed",
    "regulatory",
    "supply",
    "organizational",
    "temporary",
    "other",
    "unknown",
)


@dataclass
class Source:
    """Ссылка на первоисточник. Дата публикации и дата загрузки хранятся раздельно."""

    name: str  # ctgov | openfda | manual:<реестр>
    url: str
    record_id: str
    published_at: str | None  # дата публикации/обновления записи в источнике (ISO)
    fetched_at: str  # когда мы её загрузили (ISO, UTC)
    content_hash: str | None = None
    secondary: bool = False  # True, если сведения получены через вторичный реестр


@dataclass
class Event:
    id: str
    type: str  # ключ EVENT_TYPES
    event_date: str | None  # когда событие произошло (ISO, может быть YYYY-MM)
    title: str
    phase: str | None  # «Phase 1», «Phase 1/2», … — совмещённые фазы сохраняются
    countries: list[str]
    interventions: list[str]  # исходные названия вмешательств
    conditions: list[str]
    sponsor: str | None
    sponsor_class: str | None
    source: Source
    details: dict[str, Any] = field(default_factory=dict)  # why_stopped, enrollment, design…
    stop_reason: str | None = None  # из STOP_REASONS, только для trial_stopped
    candidate_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Candidate:
    id: str  # нормализованный канонический ключ
    name: str  # отображаемое имя (МНН, если известно, иначе код)
    aliases: list[str]
    modality: str  # small_molecule | peptide | antibody | cell_gene | other
    areas: list[str]
    conditions: list[str]
    sponsors: list[str]
    sponsor_classes: list[str]
    countries: list[str]
    max_phase: str | None
    trial_ids: list[str]
    event_ids: list[str]
    merge_evidence: list[dict[str, str]]  # почему записи объединены
    combination_only: bool = False
    known_approved_us: bool = False
    novel: bool = True  # код разработки или основа МНН; иначе вероятно старый препарат/БАД
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
