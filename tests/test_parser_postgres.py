# ruff: noqa: F811
"""Запись парсера в настоящий PostgreSQL 17 (нужен TEST_DATABASE_URL, иначе пропуск)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.db.models import News
from app.parser import ParserError, ingest
from app.parser.storage import SaveResult, save_news
from tests.test_postgres import migrated_connection, postgres_session  # noqa: F401

pytestmark = pytest.mark.integration

DATE = datetime(2026, 10, 21, 12, tzinfo=UTC)


def item(n: int, **overrides):
    values = {
        "title": f"Заголовок {n}",
        "text": f"Текст {n}",
        "source": "Тест",
        "url": f"https://example.test/parser/{n}",
        "published_at": DATE,
    }
    values.update(overrides)
    return values


def count(session) -> int:
    return session.scalar(select(func.count()).select_from(News))


def test_insert_and_rerun_is_idempotent(postgres_session):
    items = [item(1), item(2), item(3)]
    assert save_news(postgres_session, items) == SaveResult(3, 3, 0)
    postgres_session.commit()
    assert save_news(postgres_session, items) == SaveResult(3, 0, 3)
    postgres_session.commit()
    assert count(postgres_session) == 3


def test_existing_row_is_not_overwritten(postgres_session):
    save_news(postgres_session, [item(1, title="оригинал")])
    postgres_session.commit()
    save_news(postgres_session, [item(1, title="изменённый", text="другой")])
    postgres_session.commit()
    row = postgres_session.scalars(select(News)).one()
    assert row.title == "оригинал" and row.text == "Текст 1"


def test_mixed_new_and_existing(postgres_session):
    save_news(postgres_session, [item(1)])
    result = save_news(postgres_session, [item(1), item(2)])
    assert result == SaveResult(2, 1, 1)
    postgres_session.commit()
    assert count(postgres_session) == 2


def test_batches_over_batch_size(postgres_session):
    result = save_news(postgres_session, [item(n) for n in range(25)], batch_size=10)
    postgres_session.commit()
    assert result.inserted == 25 and count(postgres_session) == 25


def test_values_roundtrip_with_cyrillic_multiline_text_and_timezone(postgres_session):
    msk = datetime(2026, 10, 21, 15, tzinfo=UTC)
    save_news(
        postgres_session,
        [item(1, text="Первый абзац.\n\nВторой «абзац».", published_at=msk)],
    )
    postgres_session.commit()
    postgres_session.expire_all()
    row = postgres_session.scalars(select(News)).one()
    assert row.text == "Первый абзац.\n\nВторой «абзац»."
    assert row.published_at == msk and row.published_at.utcoffset() == timedelta(0)
    assert row.id is not None


def test_ingestion_commits_per_source_and_survives_failed_source(
    postgres_session,
    monkeypatch,
):
    def broken(*, since=None):
        raise ParserError("down")

    monkeypatch.setattr(
        ingest,
        "SOURCES",
        {"ok": lambda *, since=None: [item(1), item(2)], "broken": broken},
    )
    results = ingest.run_ingestion(session=postgres_session)
    assert results == {"ok": SaveResult(2, 2, 0), "broken": None}
    assert count(postgres_session) == 2
