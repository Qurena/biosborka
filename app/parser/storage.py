"""Запись результатов парсеров в таблицу ``news`` (PostgreSQL, ``ON CONFLICT DO NOTHING``)."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import News
from app.parser.common import ParsedNews

logger = logging.getLogger("app.parser")

# 5 колонок на запись: батч в 500 строк даёт 2500 параметров, далеко от лимита PostgreSQL (65535).
BATCH_SIZE = 500
NEWS_KEYS = frozenset({"title", "text", "source", "url", "published_at"})


@dataclass(frozen=True)
class SaveResult:
    received: int  # записей передано (после удаления повторов URL внутри списка)
    inserted: int  # новых строк в БД
    skipped_existing: int  # URL уже был в БД: строка не тронута


def save_news(
    session: Session, items: Iterable[ParsedNews], *, batch_size: int = BATCH_SIZE
) -> SaveResult:
    """Вставить новости; строки с уже существующим ``url`` пропускаются без изменений.

    Функция идемпотентна: повторный вызов с теми же данными добавляет 0 строк.
    ``commit`` не выполняется — транзакцией управляет вызывающий код.
    Записи с неверным набором ключей отклоняются целиком (``ValueError``), до обращения к БД.
    """
    if batch_size < 1:
        raise ValueError("batch_size должен быть положительным")

    unique: dict[str, ParsedNews] = {}
    for item in items:
        if set(item) != NEWS_KEYS:
            raise ValueError(f"Ожидались ключи {sorted(NEWS_KEYS)}, получены {sorted(item)}")
        unique.setdefault(item["url"], item)  # при повторе URL остаётся первая запись

    rows: Sequence[ParsedNews] = list(unique.values())
    inserted = 0
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        statement = (
            insert(News)
            .values([dict(row) for row in batch])
            .on_conflict_do_nothing(index_elements=["url"])
            .returning(News.url)
        )
        inserted += len(session.execute(statement).all())

    result = SaveResult(
        received=len(rows), inserted=inserted, skipped_existing=len(rows) - inserted
    )
    logger.info(
        "news: получено=%d добавлено=%d уже_были=%d",
        result.received,
        result.inserted,
        result.skipped_existing,
    )
    return result
