"""Парсеры внешних новостей: по одной функции на источник.

Каждая функция имеет сигнатуру ``(*, since: datetime | None = None) -> list[ParsedNews]``.
Новый источник = новый модуль рядом + строка в ``SOURCES``; общий код — в ``common``.
"""

import logging
from collections.abc import Callable
from datetime import datetime

from app.parser.common import ParsedNews, ParserError
from app.parser.kommersant import parse_kommersant_news
from app.parser.storage import SaveResult, save_news
from app.parser.vedomosti import parse_vedomosti_news

ParserFunction = Callable[..., list[ParsedNews]]

SOURCES: dict[str, ParserFunction] = {
    "kommersant": parse_kommersant_news,
    "vedomosti": parse_vedomosti_news,
}

__all__ = [
    "SOURCES",
    "ParsedNews",
    "ParserError",
    "ParserFunction",
    "SaveResult",
    "parse_kommersant_news",
    "parse_vedomosti_news",
    "save_news",
]


def parse_all(*, since: datetime | None = None) -> dict[str, list[ParsedNews]]:
    """Вызвать все источники; сбой одного не останавливает остальные (результат ``[]``)."""
    results: dict[str, list[ParsedNews]] = {}
    for name, function in SOURCES.items():
        try:
            results[name] = function(since=since)
        except ParserError:
            logging.getLogger("app.parser").exception("Источник %s недоступен", name)
            results[name] = []
    return results
