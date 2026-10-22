"""Парсер экономической RSS-ленты «Коммерсанта» (без AI, без БД)."""

from __future__ import annotations

from datetime import datetime

from app.parser.common import (
    ParsedNews,
    RawItem,
    collect_news,
    fetch_feed,
    parse_rss_items,
    resolve_since,
)

SOURCE_NAME = "Коммерсантъ"
# Адрес без ?utm_source=...: метка не выбирает раздел.
FEED_URL = "https://www.kommersant.ru/rss/section-economics.xml"
# Лента раздела «Экономика» уже деловая; проверка по <category> страхует от того,
# что в неё попадёт материал другой рубрики. Запись без категории не отбрасывается.
ALLOWED_CATEGORIES = frozenset({"экономика"})


def is_relevant(raw: RawItem) -> bool:
    if not raw.category or not raw.category.strip():
        return True
    return raw.category.strip().casefold() in ALLOWED_CATEGORIES


def parse_kommersant_news(*, since: datetime | None = None) -> list[ParsedNews]:
    """Загрузить RSS «Коммерсанта» и вернуть новости с ``published_at >= since``.

    ``since=None`` — последние 72 часа. Naive ``since`` вызывает ``ValueError``.
    Сбой сети/HTTP/XML — ``ParserError`` (наследник ``RuntimeError``).
    """
    since = resolve_since(since)
    raw_items = parse_rss_items(fetch_feed(FEED_URL))
    return collect_news(
        raw_items,
        source=SOURCE_NAME,
        since=since,
        base_url=FEED_URL,
        is_relevant=is_relevant,
        log_name="kommersant",
    )
