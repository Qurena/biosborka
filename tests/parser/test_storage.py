from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.parser import ParserError, ingest, storage
from app.parser.storage import SaveResult, save_news

DATE = datetime(2026, 10, 21, 12, tzinfo=UTC)


def make_item(n: int, **overrides):
    item = {
        "title": f"Заголовок {n}",
        "text": f"Текст {n}",
        "source": "Тест",
        "url": f"https://example.test/news/{n}",
        "published_at": DATE,
    }
    item.update(overrides)
    return item


def fake_session(*, existing: set[str] | None = None):
    """Сессия, имитирующая ON CONFLICT DO NOTHING: возвращает только новые URL."""
    existing = set(existing or ())
    session = MagicMock(spec=Session)
    statements = []

    def execute(statement):
        statements.append(statement)
        compiled = statement.compile(dialect=postgresql.dialect())
        new_urls = [
            value
            for key, value in compiled.params.items()
            if key.startswith("url_m") and value not in existing
        ]
        existing.update(new_urls)
        result = MagicMock()
        result.all.return_value = [(url,) for url in new_urls]
        return result

    session.execute.side_effect = execute
    session.statements = statements
    return session


def test_statement_is_insert_on_conflict_do_nothing_on_url():
    session = fake_session()
    save_news(session, [make_item(1)])
    sql = str(session.statements[0].compile(dialect=postgresql.dialect()))
    assert sql.startswith("INSERT INTO news (id, title, text, source, url, published_at)")
    assert "ON CONFLICT (url) DO NOTHING" in sql
    assert "RETURNING news.url" in sql


def test_counts_inserted_and_existing():
    session = fake_session(existing={"https://example.test/news/2"})
    result = save_news(session, [make_item(1), make_item(2), make_item(3)])
    assert result == SaveResult(received=3, inserted=2, skipped_existing=1)


def test_second_call_with_same_data_inserts_nothing():
    session = fake_session()
    items = [make_item(1), make_item(2)]
    assert save_news(session, items).inserted == 2
    assert save_news(session, items) == SaveResult(received=2, inserted=0, skipped_existing=2)


def test_duplicate_urls_inside_list_keep_first_record():
    session = fake_session()
    first = make_item(1, title="первая")
    second = make_item(1, title="вторая")
    result = save_news(session, [first, second])
    assert result.received == 1
    params = session.statements[0].compile(dialect=postgresql.dialect()).params
    assert params["title_m0"] == "первая"


def test_empty_input_does_not_touch_database():
    session = fake_session()
    assert save_news(session, []) == SaveResult(0, 0, 0)
    session.execute.assert_not_called()


def test_batches_are_split_by_batch_size():
    session = fake_session()
    result = save_news(session, [make_item(n) for n in range(5)], batch_size=2)
    assert session.execute.call_count == 3
    assert result.inserted == 5


def test_default_batch_size_is_safe_for_postgres_parameter_limit():
    assert storage.BATCH_SIZE * 5 < 65535


def test_invalid_batch_size_raises():
    with pytest.raises(ValueError):
        save_news(fake_session(), [make_item(1)], batch_size=0)


@pytest.mark.parametrize(
    "broken",
    [
        {"title": "t", "text": "x", "source": "s", "url": "u"},
        {**make_item(1), "id": "123"},
        {**make_item(1), "fetched_at": DATE},
    ],
)
def test_wrong_keys_are_rejected_before_any_query(broken):
    session = fake_session()
    with pytest.raises(ValueError):
        save_news(session, [make_item(0), broken])
    session.execute.assert_not_called()


def test_save_news_does_not_commit_or_rollback():
    session = fake_session()
    save_news(session, [make_item(1)])
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_generator_input_is_accepted():
    session = fake_session()
    assert save_news(session, (make_item(n) for n in range(3))).inserted == 3


# --- ingest ------------------------------------------------------------------------


def patch_sources(monkeypatch, **sources):
    monkeypatch.setattr(ingest, "SOURCES", sources)


def test_ingestion_saves_each_source_in_its_own_transaction(monkeypatch):
    patch_sources(
        monkeypatch,
        a=lambda *, since=None: [make_item(1)],
        b=lambda *, since=None: [make_item(2), make_item(3)],
    )
    session = fake_session()
    results = ingest.run_ingestion(session=session)
    assert results == {"a": SaveResult(1, 1, 0), "b": SaveResult(2, 2, 0)}
    assert session.commit.call_count == 2
    session.close.assert_not_called()  # чужую сессию не закрываем


def test_failed_source_is_rolled_back_and_does_not_stop_others(monkeypatch):
    def broken(*, since=None):
        raise ParserError("down")

    patch_sources(monkeypatch, a=broken, b=lambda *, since=None: [make_item(2)])
    session = fake_session()
    results = ingest.run_ingestion(session=session)
    assert results["a"] is None and results["b"] == SaveResult(1, 1, 0)
    assert session.rollback.call_count == 1 and session.commit.call_count == 1


def test_unexpected_error_rolls_back_and_propagates(monkeypatch):
    patch_sources(monkeypatch, a=lambda *, since=None: [make_item(1)])
    session = fake_session()
    session.commit.side_effect = RuntimeError("db gone")
    with pytest.raises(RuntimeError):
        ingest.run_ingestion(session=session)
    session.rollback.assert_called_once()


def test_sources_can_be_selected_and_unknown_rejected(monkeypatch):
    called = []
    patch_sources(
        monkeypatch,
        a=lambda *, since=None: called.append("a") or [],
        b=lambda *, since=None: called.append("b") or [],
    )
    ingest.run_ingestion(session=fake_session(), sources=["b"])
    assert called == ["b"]
    with pytest.raises(ValueError):
        ingest.run_ingestion(session=fake_session(), sources=["nope"])


def test_since_is_passed_to_sources(monkeypatch):
    seen = []
    patch_sources(monkeypatch, a=lambda *, since=None: seen.append(since) or [])
    ingest.run_ingestion(since=DATE, session=fake_session())
    assert seen == [DATE]


@pytest.mark.parametrize("failed, code", [(False, 0), (True, 1)])
def test_cli_exit_code_and_output(monkeypatch, capsys, failed, code):
    result = None if failed else SaveResult(2, 1, 1)
    monkeypatch.setattr(ingest, "run_ingestion", lambda **kw: {"a": result})
    assert ingest.main(["--hours", "24"]) == code
    out = capsys.readouterr().out
    assert ("ОШИБКА" in out) is failed
    assert failed or "добавлено=1" in out
