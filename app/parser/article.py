"""Извлечение текста статьи из HTML-страницы без AI.

Принцип: берём **только** абзацы статьи, заданные CSS-классами источника, а не «весь
видимый текст страницы». Всё остальное на странице (рекламные баннеры, карточки
«читайте также», подписи к фото, меню, подвал) лежит в других блоках и в текст не попадает.
Для нового источника достаточно описать ``ArticleSelector``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser

# Элементы без закрывающего тега: в стек вложенности не кладём.
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)
_SKIPPED_IN_PARAGRAPH = frozenset({"script", "style", "noscript"})

# Платный контент: schema.org NewsArticle с isAccessibleForFree=false. Не обходим, а пропускаем.
_PAYWALL_RE = re.compile(r'"isAccessibleForFree"\s*:\s*(?:false|"false")', re.IGNORECASE)


@dataclass(frozen=True)
class ArticleSelector:
    """Где в HTML лежит текст статьи.

    ``container_class`` — класс блока со всем телом статьи (``None`` — вся страница);
    ``paragraph_class`` — класс элемента-абзаца внутри него.
    ``drop_paragraph`` — правило отбрасывания абзаца (например, рекламной пометки).
    """

    paragraph_class: str
    container_class: str | None = None
    drop_paragraph: Callable[[str], bool] | None = None


class _ArticleExtractor(HTMLParser):
    def __init__(self, selector: ArticleSelector) -> None:
        super().__init__(convert_charrefs=True)
        self._selector = selector
        # Элемент стека: (тег, это_контейнер, это_абзац)
        self._stack: list[tuple[str, bool, bool]] = []
        self._containers = 0
        self._in_paragraph = False
        self._skip = 0
        self._buffer: list[str] = []
        self.paragraphs: list[str] = []

    def _in_scope(self) -> bool:
        return self._selector.container_class is None or self._containers > 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID_TAGS:
            if tag == "br" and self._in_paragraph:
                self._buffer.append(" ")
            return
        classes = set((dict(attrs).get("class") or "").split())
        is_container = (
            self._selector.container_class is not None and self._selector.container_class in classes
        )
        if is_container:
            self._containers += 1
        is_paragraph = (
            not self._in_paragraph
            and self._in_scope()
            and self._selector.paragraph_class in classes
        )
        if is_paragraph:
            self._in_paragraph = True
            self._buffer = []
        elif self._in_paragraph and tag in _SKIPPED_IN_PARAGRAPH:
            self._skip += 1
        self._stack.append((tag, is_container, is_paragraph))

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID_TAGS:
            return
        # Терпимо к неправильной вложенности: закрываем всё до ближайшего такого же тега.
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                while len(self._stack) > index:
                    self._close(*self._stack.pop())
                return

    def _close(self, tag: str, is_container: bool, is_paragraph: bool) -> None:
        if is_container:
            self._containers -= 1
        if self._in_paragraph and tag in _SKIPPED_IN_PARAGRAPH and self._skip:
            self._skip -= 1
        if is_paragraph:
            self._in_paragraph = False
            text = " ".join("".join(self._buffer).split())
            drop = self._selector.drop_paragraph
            if text and not (drop and drop(text)):
                self.paragraphs.append(text)
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._in_paragraph and not self._skip:
            self._buffer.append(data)


def is_paywalled(html: str) -> bool:
    """Страница помечена как платная (isAccessibleForFree=false)."""
    return bool(_PAYWALL_RE.search(html))


def extract_article_text(html: str, selector: ArticleSelector) -> str | None:
    """Текст статьи: абзацы через пустую строку; ``None`` — абзацев нет или статья платная."""
    if is_paywalled(html):
        return None
    extractor = _ArticleExtractor(selector)
    extractor.feed(html)
    extractor.close()
    # Незакрытый абзац в конце битого HTML не считаем: неполный текст хуже пустого.
    return "\n\n".join(extractor.paragraphs) or None
