"""Парсер «Ведомостей»: RSS-лента + текст статьи со страницы (без AI, без БД).

В RSS «Ведомостей» нет описаний (``description`` есть лишь у малой части записей), поэтому
``text`` здесь — **текст статьи**: по ``link`` из ленты загружается страница, из неё берутся
только абзацы статьи (см. ``article.py``), без рекламы и блоков «читайте также».
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from urllib.parse import urlsplit

from app.parser import common
from app.parser.article import ArticleSelector, extract_article_text
from app.parser.common import (
    ParsedNews,
    ParserError,
    RawItem,
    collect_news,
    fetch_feed,
    parse_rss_items,
    resolve_since,
)

SOURCE_NAME = "Ведомости"
SITE_DOMAIN = "vedomosti.ru"
DEFAULT_FEED = "news"

# Ленты со страницы https://www.vedomosti.ru/info/rss; проверены 21.10.2026 (HTTP 200,
# по 200 записей). Основная — ``news``. Другие рубрики добавляются строкой в словарь.
FEEDS: dict[str, str] = {
    "news": "https://www.vedomosti.ru/rss/news.xml",
    "business": "https://www.vedomosti.ru/rss/rubric/business.xml",
    "economics": "https://www.vedomosti.ru/rss/rubric/economics.xml",
    "finance": "https://www.vedomosti.ru/rss/rubric/finance.xml",
}

# Тело статьи — список ``article-boxes-list``; текст — абзацы ``box-paragraph__text``.
# Карточки «читайте также» (box-inset-link), фото, баннеры лежат в других блоках.
# Абзац с юридической пометкой рекламы (маркировка: «Реклама.», токен erid) не относится к тексту.
_AD_PARAGRAPH_RE = re.compile(r"^\s*(?:на правах )?реклам[аы]\b|\berid\b", re.IGNORECASE)

ARTICLE_SELECTOR = ArticleSelector(
    container_class="article-boxes-list",
    paragraph_class="box-paragraph__text",
    drop_paragraph=lambda text: bool(_AD_PARAGRAPH_RE.search(text)),
)

# По требованию к фильтру тематики исключаем рубрики без бизнес-значения: «Общество»
# (криминальная и бытовая хроника) и «Стиль жизни» (культура, спорт, досуг), а также
# «Политика / Армия и спецслужбы». Остальное, включая международные события
# (санкции, торговля, рынки), оставляем: ранжирование по бизнесу выполняет другой модуль.
EXCLUDED_TOP_CATEGORIES = frozenset({"общество", "стиль жизни"})
EXCLUDED_CATEGORIES = frozenset({"политика / армия и спецслужбы"})


def is_relevant(raw: RawItem) -> bool:
    if not raw.category or not raw.category.strip():
        return True
    parts = [part.strip().casefold() for part in raw.category.split("/")]
    if parts[0] in EXCLUDED_TOP_CATEGORIES:
        return False
    return " / ".join(parts) not in EXCLUDED_CATEGORIES


def load_article_text(url: str) -> str | None:
    """Загрузить страницу статьи «Ведомостей» и вернуть её текст.

    ``None`` — абзацев статьи нет или статья платная. ``ParserError`` — страница не
    загрузилась либо ссылка ведёт не на vedomosti.ru.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https"):
        raise ParserError(f"Разрешены только http(s)-ссылки: {url}")
    if host != SITE_DOMAIN and not host.endswith("." + SITE_DOMAIN):
        raise ParserError(f"Ссылка вне {SITE_DOMAIN}: {url}")
    page = fetch_feed(url)
    time.sleep(common.ARTICLE_REQUEST_DELAY_SECONDS)
    return extract_article_text(page.decode("utf-8", errors="replace"), ARTICLE_SELECTOR)


def parse_vedomosti_news(
    *, since: datetime | None = None, feed: str = DEFAULT_FEED
) -> list[ParsedNews]:
    """Загрузить RSS «Ведомостей» и вернуть новости с текстом статьи, ``published_at >= since``.

    ``feed`` — ключ из ``FEEDS`` (по умолчанию ``news``). ``since=None`` — последние 72 часа;
    naive ``since`` вызывает ``ValueError``; неизвестная лента — ``ValueError``.
    Записи без текста статьи и платные пропускаются; сбой ленты — ``ParserError``.
    """
    if feed not in FEEDS:
        raise ValueError(f"Неизвестная лента {feed!r}; доступны: {', '.join(FEEDS)}")
    since = resolve_since(since)
    feed_url = FEEDS[feed]
    raw_items = parse_rss_items(fetch_feed(feed_url))
    return collect_news(
        raw_items,
        source=SOURCE_NAME,
        since=since,
        base_url=feed_url,
        is_relevant=is_relevant,
        article_text=load_article_text,
        log_name=f"vedomosti/{feed}",
    )
