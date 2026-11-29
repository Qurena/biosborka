"""Загрузка JSON с повторами и кэшем на диске (воспроизводимость срезов)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from app.parser.common import fetch_feed  # тот же надёжный загрузчик, что в Альфа-Хаке

MAX_BYTES = 60 * 1024 * 1024


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def get_json(url: str, cache_dir: Path | None = None, refresh: bool = False) -> tuple[dict, str]:
    """Вернуть (json, fetched_at). С cache_dir повторный запуск читает тот же ответ."""
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(url.encode()).hexdigest()[:32]
        path = cache_dir / f"{key}.json"
        if path.exists() and not refresh:
            stored = json.loads(path.read_text(encoding="utf-8"))
            return stored["body"], stored["fetched_at"]
    body = json.loads(fetch_feed(url, max_bytes=MAX_BYTES).decode("utf-8"))
    fetched_at = utc_now_iso()
    if cache_dir is not None:
        path.write_text(
            json.dumps({"url": url, "fetched_at": fetched_at, "body": body}, ensure_ascii=False),
            encoding="utf-8",
        )
    return body, fetched_at


def content_hash(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]
