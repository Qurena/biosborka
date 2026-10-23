"""Выгрузка таблицы ``news`` в JSONL (UTF-8, одна новость на строку) для других модулей.

    uv run python -m app.parser.export --out exports/news.jsonl

Формат строки: ``id``, ``title``, ``text``, ``source``, ``url``, ``published_at`` (ISO 8601 в UTC).
Новости идут от новых к старым. Файл содержит тексты статей: не публикуйте его в открытом доступе.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import News
from app.db.session import get_engine


def export_news_jsonl(session: Session, path: Path) -> int:
    """Записать все новости в файл; вернуть их число. Файл создаётся целиком заново."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    statement = select(News).order_by(News.published_at.desc(), News.url)
    # newline="\n": одинаковые окончания строк на любой ОС.
    with path.open("w", encoding="utf-8", newline="\n") as file:
        for news in session.scalars(statement):
            record = {
                "id": str(news.id),
                "title": news.title,
                "text": news.text,
                "source": news.source,
                "url": news.url,
                "published_at": news.published_at.astimezone(UTC).isoformat(),
            }
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Выгрузить новости из БД в JSONL")
    parser.add_argument("--out", required=True, type=Path, help="путь к .jsonl")
    args = parser.parse_args(argv)
    with Session(get_engine()) as session:
        count = export_news_jsonl(session, args.out)
    print(f"Выгружено новостей: {count} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
