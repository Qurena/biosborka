"""Выгрузка news в JSONL: round-trip через настоящий PostgreSQL (нужен TEST_DATABASE_URL)."""

# ruff: noqa: F811
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.parser import export
from app.parser.export import export_news_jsonl
from app.parser.storage import save_news
from tests.test_postgres import migrated_connection, postgres_session  # noqa: F401

pytestmark = pytest.mark.integration

BASE = datetime(2026, 10, 21, 12, tzinfo=UTC)


def item(n, **overrides):
    values = {
        "title": f"Заголовок {n}",
        "text": f"Первый абзац {n}.\n\nВторой «абзац» {n}.",
        "source": "Тест",
        "url": f"https://example.test/export/{n}",
        "published_at": BASE - timedelta(hours=n),
    }
    values.update(overrides)
    return values


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_export_roundtrip_keeps_text_cyrillic_newlines_and_order(postgres_session, tmp_path):
    save_news(postgres_session, [item(2), item(0), item(1)])
    postgres_session.commit()
    postgres_session.execute(text("SET LOCAL TIME ZONE 'Europe/Moscow'"))
    path = tmp_path / "out" / "news.jsonl"  # каталог создаётся сам
    assert export_news_jsonl(postgres_session, path) == 3
    rows = read_lines(path)
    assert [r["url"] for r in rows] == [f"https://example.test/export/{n}" for n in (0, 1, 2)]
    assert set(rows[0]) == {"id", "title", "text", "source", "url", "published_at"}
    assert rows[0]["text"] == "Первый абзац 0.\n\nВторой «абзац» 0."
    assert datetime.fromisoformat(rows[0]["published_at"]) == BASE
    assert rows[0]["published_at"].endswith("+00:00")
    assert len({r["id"] for r in rows}) == 3


def test_export_empty_table_creates_empty_file(postgres_session, tmp_path):
    path = tmp_path / "empty.jsonl"
    assert export_news_jsonl(postgres_session, path) == 0
    assert path.read_text(encoding="utf-8") == ""


def test_export_overwrites_existing_file(postgres_session, tmp_path):
    path = tmp_path / "news.jsonl"
    path.write_text("старое содержимое\n", encoding="utf-8")
    save_news(postgres_session, [item(0)])
    export_news_jsonl(postgres_session, path)
    assert len(read_lines(path)) == 1


def test_lines_use_unix_newlines_and_no_ascii_escaping(postgres_session, tmp_path):
    save_news(postgres_session, [item(0)])
    path = tmp_path / "news.jsonl"
    export_news_jsonl(postgres_session, path)
    raw = path.read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"\n")
    assert "Заголовок 0".encode() in raw  # кириллица без \uXXXX


def test_cli_prints_count(monkeypatch, capsys, tmp_path):
    from unittest.mock import MagicMock

    session = MagicMock()
    session.__enter__.return_value = session
    monkeypatch.setattr(export, "Session", lambda engine: session)
    monkeypatch.setattr(export, "get_engine", lambda: MagicMock())
    monkeypatch.setattr(export, "export_news_jsonl", lambda s, p: 7)
    assert export.main(["--out", str(tmp_path / "x.jsonl")]) == 0
    assert "Выгружено новостей: 7" in capsys.readouterr().out
