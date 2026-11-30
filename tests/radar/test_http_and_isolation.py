"""Загрузчик радара и независимость приложения от БД (деплой без SQLAlchemy/psycopg)."""

import io
import json
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

from app.radar.sources import http

ROOT = Path(__file__).resolve().parents[2]


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_rejects_non_http_scheme():
    with pytest.raises(http.FetchError):
        http.fetch("file:///etc/passwd")


def test_retries_then_succeeds():
    calls = []

    def opener(req, timeout):
        calls.append(req.full_url)
        if len(calls) < 3:
            raise urllib.error.URLError("сеть")
        return _Resp(b'{"ok": 1}')

    sleeps = []
    assert http.fetch("https://x.test/a", opener=opener, sleep=sleeps.append) == b'{"ok": 1}'
    assert len(calls) == 3 and sleeps == [2.0, 4.0]


def test_gives_up_after_attempts():
    def opener(req, timeout):
        raise TimeoutError

    with pytest.raises(http.FetchError):
        http.fetch("https://x.test/a", opener=opener, sleep=lambda s: None, attempts=2)


def test_size_limit_not_retried():
    calls = []

    def opener(req, timeout):
        calls.append(1)
        return _Resp(b"x" * 11)

    with pytest.raises(http.FetchError):
        http.fetch("https://x.test/a", opener=opener, max_bytes=10, sleep=lambda s: None)
    assert len(calls) == 1


def test_cache_makes_runs_reproducible(tmp_path):
    n = []

    def fetcher(url):
        n.append(url)
        return json.dumps({"v": len(n)}).encode()

    a, ta = http.get_json("https://x.test/q?a=1", tmp_path, fetcher=fetcher)
    b, tb = http.get_json("https://x.test/q?a=1", tmp_path, fetcher=fetcher)
    assert a == b == {"v": 1} and ta == tb and len(n) == 1
    c, _ = http.get_json("https://x.test/q?a=1", tmp_path, refresh=True, fetcher=fetcher)
    assert c == {"v": 2}


def test_content_hash_stable_and_order_independent():
    assert http.content_hash({"a": 1, "b": 2}) == http.content_hash({"b": 2, "a": 1})
    assert http.content_hash({"a": 1}) != http.content_hash({"a": 2})


def test_radar_app_imports_without_database_stack():
    code = (
        "import sys, app.radar_app; "
        "bad=[m for m in ('sqlalchemy','psycopg','app.db','app.parser') if m in sys.modules]; "
        "print(','.join(bad))"
    )
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "", f"радар тянет лишнее: {res.stdout}"
