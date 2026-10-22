"""Общие функции RSS-парсеров внешних новостей (без AI и без доступа к БД).

Источник-специфичный модуль (например, ``kommersant.py``) задаёт URL ленты,
название источника и правило тематики, а всё остальное — загрузка, разбор XML,
очистка текста, нормализация URL/даты, фильтры и дедупликация — берёт отсюда.
"""

from __future__ import annotations

import logging
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import TypedDict
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

logger = logging.getLogger("app.parser")

DEFAULT_WINDOW = timedelta(hours=72)
# Допуск на расхождение часов: публикации «из будущего» дальше него отбрасываются.
FUTURE_TOLERANCE = timedelta(minutes=5)

HTTP_TIMEOUT_SECONDS = 15
HTTP_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1.0
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
# Загрузка страниц статей: параллельность ограничена, чтобы не нагружать сайт.
ARTICLE_WORKERS = 4
ARTICLE_REQUEST_DELAY_SECONDS = 0.3
# Короче — это не статья (навигация, заглушка), запись пропускается.
MIN_ARTICLE_CHARS = 50
USER_AGENT = "Mozilla/5.0 (compatible; AlfaHackNewsParser/0.1)"


class ParsedNews(TypedDict):
    """Пять полей, которые парсер передаёт backend; ключи равны колонкам ``news``."""

    title: str
    text: str
    source: str
    url: str
    published_at: datetime


class ParserError(RuntimeError):
    """Сбой загрузки или разбора источника (не «пустая лента»)."""


@dataclass(frozen=True)
class RawItem:
    """Сырой ``<item>`` RSS: только строки как в XML, без обработки."""

    title: str | None
    description: str | None
    link: str | None
    pub_date: str | None
    category: str | None


def utcnow() -> datetime:
    """Текущий момент UTC; вынесен в функцию, чтобы тесты могли его подменить."""
    return datetime.now(UTC)


def resolve_since(since: datetime | None) -> datetime:
    """Вернуть границу отбора: переданную aware-дату или «сейчас минус 72 часа»."""
    if since is None:
        return utcnow() - DEFAULT_WINDOW
    if since.tzinfo is None or since.utcoffset() is None:
        raise ValueError("since должен быть timezone-aware datetime")
    return since


# --- загрузка -------------------------------------------------------------------


def fetch_feed(
    url: str,
    *,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    attempts: int = HTTP_ATTEMPTS,
    max_bytes: int = MAX_RESPONSE_BYTES,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    """Скачать ленту: конечный timeout, ограниченное число повторов и размера ответа."""
    if urlsplit(url).scheme.lower() not in ("http", "https"):
        raise ParserError(f"Разрешены только http(s)-адреса: {url}")
    # Accept: */* намеренно: защита Коммерсанта отвечает 406 на «application/rss+xml».
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                # Слишком большой ответ повторами не исправить.
                raise ParserError(f"Ответ {url} больше {max_bytes} байт")
            return body
        except ParserError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            logger.warning("Загрузка %s: попытка %d/%d не удалась: %s", url, attempt, attempts, exc)
            if attempt < attempts:
                sleep(RETRY_BACKOFF_SECONDS * attempt)
    raise ParserError(f"Не удалось загрузить {url}: {last_error}") from last_error


# --- разбор XML -----------------------------------------------------------------


def _child_text(item: ET.Element, tag: str) -> str | None:
    element = item.find(tag)
    return element.text if element is not None else None


def parse_rss_items(xml_bytes: bytes) -> list[RawItem]:
    """Разобрать RSS 2.0 библиотекой XML; при некорректном XML — ``ParserError``."""
    head = xml_bytes[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in xml_bytes[:65536].upper():
        # RSS не нуждается в DTD; запрет защищает от «взрыва» внешних сущностей.
        raise ParserError("RSS с DOCTYPE/ENTITY отклонён")
    try:
        root = ET.fromstring(xml_bytes.lstrip(b"\xef\xbb\xbf"))
    except ET.ParseError as exc:
        raise ParserError(f"Некорректный XML: {exc}") from exc
    if root.tag != "rss":
        raise ParserError(f"Ожидался корневой элемент rss, получен {root.tag!r}")
    return [
        RawItem(
            title=_child_text(item, "title"),
            description=_child_text(item, "description"),
            link=_child_text(item, "link"),
            pub_date=_child_text(item, "pubDate"),
            category=_child_text(item, "category"),
        )
        for item in root.iter("item")
    ]


# --- очистка и нормализация -----------------------------------------------------


class _TextExtractor(HTMLParser):
    _BREAKING = {"br", "p", "div", "li", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in self._BREAKING:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag in self._BREAKING:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def clean_text(value: str | None) -> str:
    """Убрать HTML-теги, декодировать entities, свернуть пробелы; None → ``""``."""
    if not value:
        return ""
    extractor = _TextExtractor()
    extractor.feed(value)
    extractor.close()
    # HTMLParser (convert_charrefs=True) уже декодировал entities; split() сворачивает и NBSP.
    return " ".join("".join(extractor.parts).split())


def normalize_url(link: str | None, base_url: str | None = None) -> str | None:
    """Абсолютная http(s)-ссылка без fragment и ``utm_*``; иначе ``None``."""
    if not link or not link.strip():
        return None
    absolute = urljoin(base_url, link.strip()) if base_url else link.strip()
    parts = urlsplit(absolute)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
    ]
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), "")
    )


def parse_pub_date(value: str | None) -> datetime | None:
    """RSS-дата (RFC 822) → aware ``datetime`` в UTC; без пояса/дата невалидна → ``None``."""
    if not value or not value.strip():
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return None
    # «-0000» в RFC 822 означает неизвестный пояс: дату не выдумываем.
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


# --- сборка результата ----------------------------------------------------------


def collect_news(
    raw_items: Iterable[RawItem],
    *,
    source: str,
    since: datetime,
    base_url: str | None = None,
    is_relevant: Callable[[RawItem], bool] | None = None,
    article_text: Callable[[str], str | None] | None = None,
    fetch_workers: int = ARTICLE_WORKERS,
    log_name: str | None = None,
) -> list[ParsedNews]:
    """Применить очистку и фильтры; вернуть записи от новых к старым.

    По умолчанию ``text`` — очищенное описание RSS (обязательное). Если передан
    ``article_text(url)``, ``text`` — текст статьи с её страницы: описание RSS тогда
    не нужно, а страницы загружаются только для записей, прошедших все остальные фильтры.
    ``article_text`` возвращает ``None`` (текста нет/платная статья — запись пропускается)
    или бросает ``ParserError`` (страница не загрузилась — запись пропускается; если не
    загрузилась ни одна страница, сбой считается сбоем источника).
    Пропуски считаются по причинам и пишутся одной строкой в лог.
    """
    stats: Counter[str] = Counter()
    now = utcnow()
    seen_urls: set[str] = set()
    candidates: list[tuple[str, str, str, datetime]] = []  # title, text, url, published_at

    for raw in raw_items:
        stats["read"] += 1
        title = clean_text(raw.title)
        text = clean_text(raw.description)
        url = normalize_url(raw.link, base_url)
        published_at = parse_pub_date(raw.pub_date)

        if not title or (article_text is None and not text):
            stats["skipped_missing_field"] += 1
        elif url is None:
            stats["skipped_bad_url"] += 1
        elif published_at is None:
            stats["skipped_bad_date"] += 1
        elif published_at > now + FUTURE_TOLERANCE:
            stats["skipped_future_date"] += 1
        elif published_at < since:
            stats["skipped_old"] += 1
        elif is_relevant is not None and not is_relevant(raw):
            stats["skipped_topic"] += 1
        elif url in seen_urls:
            stats["skipped_duplicate"] += 1
        else:
            seen_urls.add(url)
            candidates.append((title, text, url, published_at))

    if article_text is not None:
        candidates = _attach_article_texts(candidates, article_text, fetch_workers, stats)

    result = [
        ParsedNews(title=title, text=text, source=source, url=url, published_at=published_at)
        for title, text, url, published_at in candidates
    ]
    result.sort(key=lambda item: item["published_at"], reverse=True)
    logger.info(
        "%s: прочитано=%d возвращено=%d пропущено: поле=%d url=%d дата=%d будущая=%d "
        "старше_since=%d тематика=%d дубли=%d нет_текста_статьи=%d ошибка_страницы=%d",
        log_name or source,
        stats["read"],
        len(result),
        stats["skipped_missing_field"],
        stats["skipped_bad_url"],
        stats["skipped_bad_date"],
        stats["skipped_future_date"],
        stats["skipped_old"],
        stats["skipped_topic"],
        stats["skipped_duplicate"],
        stats["skipped_no_article_text"],
        stats["skipped_article_error"],
    )
    return result


def _attach_article_texts(
    candidates: list[tuple[str, str, str, datetime]],
    article_text: Callable[[str], str | None],
    workers: int,
    stats: Counter[str],
) -> list[tuple[str, str, str, datetime]]:
    """Загрузить тексты статей параллельно (ограниченно); вернуть записи с текстом."""

    def load(url: str) -> tuple[str | None, bool]:
        try:
            return article_text(url), False
        except ParserError as exc:
            logger.warning("Статья %s не загружена: %s", url, exc)
            return None, True

    if not candidates:
        return []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        loaded = list(pool.map(load, [url for _, _, url, _ in candidates]))

    if all(failed for _, failed in loaded):
        raise ParserError(f"Не загрузилась ни одна из {len(candidates)} страниц статей")

    kept: list[tuple[str, str, str, datetime]] = []
    for (title, _, url, published_at), (text, failed) in zip(candidates, loaded, strict=True):
        if failed:
            stats["skipped_article_error"] += 1
        elif not text or len(text) < MIN_ARTICLE_CHARS:
            stats["skipped_no_article_text"] += 1
        else:
            kept.append((title, text, url, published_at))
    return kept
