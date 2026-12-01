"""Загрузка JSON с повторами и кэшем на диске (воспроизводимость срезов).

Логика загрузчика та же, что в Альфа-Хаке (app.parser.common.fetch_feed): только http(s),
конечный таймаут, ограниченные повторы и размер ответа. Код продублирован намеренно:
пакет app.parser тянет SQLAlchemy, а радар должен работать без БД.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

MAX_BYTES = 60 * 1024 * 1024
TIMEOUT_SECONDS = 60
ATTEMPTS = 3
BACKOFF_SECONDS = 2.0
USER_AGENT = "BiosborkaRadar/1.0 (+research prototype)"

logger = logging.getLogger(__name__)


class FetchError(RuntimeError):
    pass


class Offline(FetchError):
    """Режим повтора: ответа нет в архиве, а сеть запрещена."""


_CACHE_ONLY = ContextVar("radar_cache_only", default=False)


def is_cache_only() -> bool:
    return _CACHE_ONLY.get()


@contextmanager
def cache_only(enabled: bool = True) -> Iterator[None]:
    token = _CACHE_ONLY.set(enabled)
    try:
        yield
    finally:
        _CACHE_ONLY.reset(token)


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def fetch(
    url: str,
    *,
    timeout: float = TIMEOUT_SECONDS,
    attempts: int = ATTEMPTS,
    max_bytes: int = MAX_BYTES,
    sleep: Callable[[float], None] = time.sleep,
    opener: Callable = urllib.request.urlopen,
) -> bytes:
    if is_cache_only():
        raise Offline(f"Нет сохранённого ответа для {url}")
    if urlsplit(url).scheme.lower() not in ("http", "https"):
        raise FetchError(f"Разрешены только http(s)-адреса: {url}")
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*"}
    )
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with opener(request, timeout=timeout) as response:
                body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise FetchError(f"Ответ {url} больше {max_bytes} байт")
            return body
        except FetchError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
            logger.warning("Загрузка %s: попытка %d/%d: %s", url, attempt, attempts, exc)
            if attempt < attempts:
                sleep(BACKOFF_SECONDS * attempt)
    raise FetchError(f"Не удалось загрузить {url}: {last}") from last


def get_json(
    url: str,
    cache_dir: Path | None = None,
    refresh: bool = False,
    fetcher: Callable[[str], bytes] | None = None,
) -> tuple[dict, str]:
    """Вернуть (json, fetched_at). С cache_dir повторный запуск читает тот же ответ."""
    path = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(url.encode()).hexdigest()[:32]
        path = cache_dir / f"{key}.json"
        if path.exists() and not refresh:
            stored = json.loads(path.read_text(encoding="utf-8"))
            return stored["body"], stored["fetched_at"]
    if is_cache_only():
        raise Offline(f"Нет сохранённого ответа для {url}")
    body = json.loads((fetcher or fetch)(url).decode("utf-8"))
    fetched_at = utc_now_iso()
    if path is not None:
        path.write_text(
            json.dumps({"url": url, "fetched_at": fetched_at, "body": body}, ensure_ascii=False),
            encoding="utf-8",
        )
    return body, fetched_at


def content_hash(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]
