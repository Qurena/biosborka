"""Периодический запуск сбора новостей (без внешних зависимостей, один процесс).

Первый запуск выполняется сразу при старте, затем каждые ``--interval-minutes`` минут.
Запуски идемпотентны (``ON CONFLICT (url) DO NOTHING``), поэтому перекрытие окон отбора
и повторы безопасны. Сбой одного запуска логируется и не останавливает планировщик.

    uv run python -m app.parser.scheduler --interval-minutes 360
    uv run python -m app.parser.scheduler --once        # один запуск и выход

Интервал по умолчанию берётся из переменной окружения ``INGEST_INTERVAL_MINUTES`` (360).
Расписание — рабочее допущение для демонстрации, не согласованное команде правило.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import threading
from collections.abc import Callable
from datetime import timedelta

from app.parser import common
from app.parser.ingest import run_ingestion

logger = logging.getLogger("app.parser")

DEFAULT_INTERVAL_MINUTES = 360
DEFAULT_WINDOW_HOURS = 72


def run_scheduler(
    interval_seconds: float,
    *,
    window: timedelta = timedelta(hours=DEFAULT_WINDOW_HOURS),
    ingest: Callable[..., dict] = run_ingestion,
    stop: threading.Event | None = None,
    max_runs: int | None = None,
) -> int:
    """Запускать сбор до сигнала остановки (или ``max_runs`` раз); вернуть число запусков."""
    if interval_seconds <= 0:
        raise ValueError("Интервал должен быть положительным")
    stop = stop or threading.Event()
    runs = 0
    while not stop.is_set():
        runs += 1
        try:
            results = ingest(since=common.utcnow() - window)
            failed = [name for name, result in results.items() if result is None]
            logger.info(
                "Запуск %d завершён; источников с ошибкой: %d %s", runs, len(failed), failed
            )
        except Exception:
            logger.exception("Запуск %d упал; планировщик продолжает работу", runs)
        if max_runs is not None and runs >= max_runs:
            break
        # Event.wait прерывается сигналом остановки сразу, а не через весь интервал.
        stop.wait(interval_seconds)
    return runs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Периодический сбор новостей в БД")
    parser.add_argument(
        "--interval-minutes",
        type=float,
        default=float(os.getenv("INGEST_INTERVAL_MINUTES", DEFAULT_INTERVAL_MINUTES)),
    )
    parser.add_argument("--hours", type=int, default=DEFAULT_WINDOW_HOURS, help="окно отбора")
    parser.add_argument("--once", action="store_true", help="один запуск и выход")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    run_scheduler(
        args.interval_minutes * 60,
        window=timedelta(hours=args.hours),
        stop=stop,
        max_runs=1 if args.once else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
