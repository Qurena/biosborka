import logging
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.parser import common, scheduler
from app.parser.scheduler import run_scheduler
from app.parser.storage import SaveResult

NOW = datetime(2026, 10, 21, 20, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    monkeypatch.setattr(common, "utcnow", lambda: NOW)


def test_runs_immediately_and_stops_at_max_runs():
    calls = []

    def ingest(**kwargs):
        calls.append(kwargs)
        return {"a": SaveResult(1, 1, 0)}

    started = time.monotonic()
    assert run_scheduler(3600, ingest=ingest, max_runs=1) == 1
    assert time.monotonic() - started < 1  # первый запуск сразу, без ожидания интервала
    assert calls == [{"since": NOW - timedelta(hours=72)}]


def test_repeats_every_interval():
    calls = []
    runs = run_scheduler(0.01, ingest=lambda **kw: calls.append(1) or {}, max_runs=4)
    assert runs == 4 and len(calls) == 4


def test_custom_window_is_applied():
    seen = []
    run_scheduler(
        0.01,
        window=timedelta(hours=24),
        ingest=lambda **kw: seen.append(kw["since"]) or {},
        max_runs=1,
    )
    assert seen == [NOW - timedelta(hours=24)]


def test_failed_run_is_logged_and_does_not_stop_scheduler(caplog):
    calls = []

    def flaky(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("db gone")
        return {}

    with caplog.at_level(logging.ERROR, logger="app.parser"):
        assert run_scheduler(0.01, ingest=flaky, max_runs=3) == 3
    assert len(calls) == 3
    assert any("упал" in r.getMessage() for r in caplog.records)


def test_source_failures_are_reported_in_log(caplog):
    with caplog.at_level(logging.INFO, logger="app.parser"):
        run_scheduler(
            0.01, ingest=lambda **kw: {"ok": SaveResult(1, 1, 0), "bad": None}, max_runs=1
        )
    assert any("ошибкой: 1" in r.getMessage() and "bad" in r.getMessage() for r in caplog.records)


def test_stop_event_interrupts_long_wait():
    stop = threading.Event()
    calls = []

    def ingest(**kwargs):
        calls.append(1)
        threading.Timer(0.1, stop.set).start()
        return {}

    started = time.monotonic()
    runs = run_scheduler(3600, ingest=ingest, stop=stop)  # интервал час, но стоп через 0,1 с
    assert runs == 1 and time.monotonic() - started < 5


def test_already_stopped_event_means_no_runs():
    stop = threading.Event()
    stop.set()
    assert run_scheduler(1, ingest=lambda **kw: pytest.fail("не должно вызываться"), stop=stop) == 0


@pytest.mark.parametrize("interval", [0, -5])
def test_non_positive_interval_is_rejected(interval):
    with pytest.raises(ValueError):
        run_scheduler(interval, ingest=lambda **kw: {})


def test_cli_once_runs_single_ingestion(monkeypatch):
    captured = {}
    monkeypatch.setattr(scheduler.signal, "signal", lambda *a: None)
    monkeypatch.setattr(
        scheduler, "run_scheduler", lambda interval, **kw: captured.update(i=interval, **kw) or 1
    )
    assert scheduler.main(["--once", "--interval-minutes", "2", "--hours", "5"]) == 0
    assert captured["i"] == 120.0
    assert captured["max_runs"] == 1 and captured["window"] == timedelta(hours=5)


def test_cli_end_to_end_once_with_real_loop(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler.signal, "signal", lambda *a: None)
    monkeypatch.setattr(
        scheduler,
        "run_scheduler",
        lambda interval, **kw: run_scheduler(
            interval, ingest=lambda **k: calls.append(k) or {}, **kw
        ),
    )
    assert scheduler.main(["--once"]) == 0
    assert calls == [{"since": NOW - timedelta(hours=72)}]


def test_cli_interval_from_environment(monkeypatch):
    captured = {}
    monkeypatch.setenv("INGEST_INTERVAL_MINUTES", "15")
    monkeypatch.setattr(scheduler.signal, "signal", lambda *a: None)
    monkeypatch.setattr(
        scheduler, "run_scheduler", lambda interval, **kw: captured.update(i=interval, **kw) or 1
    )
    scheduler.main([])
    assert captured["i"] == 900.0 and captured["max_runs"] is None
