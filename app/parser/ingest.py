"""Сбор новостей всеми источниками и запись в PostgreSQL.

Запуск (нужны миграции ``alembic upgrade head`` и ``DATABASE_URL`` в ``.env``)::

    uv run python -m app.parser.ingest
    uv run python -m app.parser.ingest --hours 24 --source vedomosti
"""

from __future__ import annotations

import argparse
import logging
from datetime import timedelta

from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.parser import SOURCES, ParserError, SaveResult, common, save_news

logger = logging.getLogger("app.parser")


def run_ingestion(
    *, since=None, sources: list[str] | None = None, session: Session | None = None
) -> dict[str, SaveResult | None]:
    """Вызвать источники и сохранить результат; сбой одного источника не мешает остальным.

    Каждый источник сохраняется в своей транзакции. Значение ``None`` в ответе означает,
    что источник упал (причина в логе); сохранённые ранее источники при этом не откатываются.
    """
    names = sources or list(SOURCES)
    unknown = [name for name in names if name not in SOURCES]
    if unknown:
        raise ValueError(f"Неизвестные источники: {unknown}; доступны: {list(SOURCES)}")

    own_session = session is None
    db = session or Session(get_engine())
    results: dict[str, SaveResult | None] = {}
    try:
        for name in names:
            try:
                items = SOURCES[name](since=since)
                results[name] = save_news(db, items)
                db.commit()
            except ParserError:
                db.rollback()
                logger.exception("Источник %s: сбор не удался", name)
                results[name] = None
            except Exception:
                db.rollback()
                raise
    finally:
        if own_session:
            db.close()
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Собрать новости и записать их в БД")
    parser.add_argument(
        "--hours", type=int, default=72, help="окно отбора, часов (по умолчанию 72)"
    )
    parser.add_argument("--source", action="append", choices=list(SOURCES), help="источник")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    since = common.utcnow() - timedelta(hours=args.hours)
    results = run_ingestion(since=since, sources=args.source)
    for name, result in results.items():
        if result is None:
            print(f"{name}: ОШИБКА (см. лог)")
        else:
            print(
                f"{name}: получено={result.received} добавлено={result.inserted} "
                f"уже_были={result.skipped_existing}"
            )
    return 1 if any(result is None for result in results.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
