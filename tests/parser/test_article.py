from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.parser import common
from app.parser.article import ArticleSelector, extract_article_text, is_paywalled
from app.parser.common import ParserError, RawItem, collect_news
from app.parser.vedomosti import ARTICLE_SELECTOR

FIXTURES = Path(__file__).parent / "fixtures" / "vedomosti"
SELECTOR = ArticleSelector(container_class="body", paragraph_class="p-text")


def html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_only_article_paragraphs_are_extracted_from_full_page():
    text = extract_article_text(html("article_full.html"), ARTICLE_SELECTOR)
    assert text == (
        "Первый абзац статьи с ссылкой на человека и «кавычками».\n\n"
        "Второй абзац с переносом строки.\n\n"
        "Третий абзац, последний."
    )


@pytest.mark.parametrize(
    "excluded",
    [
        "шапки",
        "Рекламный баннер",
        "Подпись к фото",
        "Читайте также",
        "erid",
        "ООО",
        "Баннер",
        "Подписка",
    ],
)
def test_ads_cards_captions_and_chrome_are_not_in_text(excluded):
    text = extract_article_text(html("article_full.html"), ARTICLE_SELECTOR)
    assert excluded not in text


def test_script_inside_paragraph_is_not_text():
    assert "var ad" not in extract_article_text(html("article_full.html"), ARTICLE_SELECTOR)


def test_page_without_paragraphs_returns_none():
    assert extract_article_text(html("article_empty.html"), ARTICLE_SELECTOR) is None
    assert extract_article_text("", ARTICLE_SELECTOR) is None
    assert extract_article_text("<html><body>просто текст</body></html>", ARTICLE_SELECTOR) is None


def test_paywalled_page_returns_none_even_with_visible_paragraphs():
    page = html("article_paywall.html")
    assert is_paywalled(page)
    assert extract_article_text(page, ARTICLE_SELECTOR) is None


@pytest.mark.parametrize(
    "marker, expected",
    [
        ('"isAccessibleForFree":false', True),
        ('"isAccessibleForFree": false', True),
        ('"isAccessibleForFree":"False"', True),
        ('"isAccessibleForFree":true', False),
        ("", False),
    ],
)
def test_paywall_marker_variants(marker, expected):
    assert is_paywalled("<script>{" + marker + "}</script>") is expected


def test_paragraphs_outside_container_are_ignored():
    page = (
        '<p class="p-text">снаружи</p>'
        '<div class="body"><p class="p-text">внутри</p></div>'
        '<p class="p-text">снова снаружи</p>'
    )
    assert extract_article_text(page, SELECTOR) == "внутри"


def test_container_none_takes_paragraphs_from_whole_page():
    selector = ArticleSelector(paragraph_class="p-text")
    page = '<p class="p-text">раз</p><div><p class="p-text">два</p></div>'
    assert extract_article_text(page, selector) == "раз\n\nдва"


def test_nested_inline_tags_and_entities_are_flattened():
    page = (
        '<div class="body"><p class="p-text">A <b>жирный</b> и <i>курсив</i> &amp; '
        "&laquo;текст&raquo;</p></div>"
    )
    assert extract_article_text(page, SELECTOR) == "A жирный и курсив & «текст»"


def test_unclosed_inline_tag_is_closed_by_paragraph_end():
    page = '<div class="body"><p class="p-text">A <b>жирный и текст</p></div>'
    assert extract_article_text(page, SELECTOR) == "A жирный и текст"


def test_unclosed_paragraph_is_dropped_not_half_returned():
    # Неполный текст хуже пустого: незакрытый абзац в битом HTML не возвращается.
    page = '<div class="body"><p class="p-text">обрыв без закрытия'
    assert extract_article_text(page, SELECTOR) is None


def test_drop_paragraph_rule_is_applied():
    selector = ArticleSelector(
        paragraph_class="p-text",
        container_class="body",
        drop_paragraph=lambda t: t.startswith("РЕКЛАМА"),
    )
    page = (
        '<div class="body"><p class="p-text">РЕКЛАМА что-то</p><p class="p-text">Нужный.</p></div>'
    )
    assert extract_article_text(page, selector) == "Нужный."


def test_same_class_on_nested_element_does_not_duplicate_text():
    page = (
        '<div class="body"><p class="p-text">внешний '
        '<span class="p-text">вложенный</span></p></div>'
    )
    assert extract_article_text(page, SELECTOR) == "внешний вложенный"


# --- collect_news с article_text -------------------------------------------------

NOW = datetime(2026, 10, 21, 20, 0, tzinfo=UTC)
SINCE = NOW - timedelta(hours=72)
LONG = "Длинный текст статьи, который проходит порог минимальной длины для записи в результат."


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    monkeypatch.setattr(common, "utcnow", lambda: NOW)


def item(n: int, *, description: str | None = None) -> RawItem:
    return RawItem(
        title=f"Заголовок {n}",
        description=description,
        link=f"https://example.test/news/{n}",
        pub_date="Wed, 21 Oct 2026 12:00:00 +0000",
        category=None,
    )


def test_description_is_not_required_when_article_text_loader_is_given():
    calls = []

    def loader(url):
        calls.append(url)
        return LONG

    result = collect_news([item(1), item(2)], source="S", since=SINCE, article_text=loader)
    assert len(result) == 2 and all(r["text"] == LONG for r in result)
    assert sorted(calls) == ["https://example.test/news/1", "https://example.test/news/2"]


def test_without_loader_description_stays_required():
    assert collect_news([item(1)], source="S", since=SINCE) == []


def test_article_text_replaces_rss_description():
    result = collect_news(
        [item(1, description="анонс")], source="S", since=SINCE, article_text=lambda u: LONG
    )
    assert result[0]["text"] == LONG


def test_pages_are_loaded_only_for_items_that_pass_all_other_filters():
    old = RawItem(
        "Старая", None, "https://example.test/news/old", "Mon, 01 Jan 2024 00:00:00 +0000", None
    )
    calls = []
    collect_news(
        [item(1), item(1), old, RawItem("", None, "https://example.test/x", None, None)],
        source="S",
        since=SINCE,
        article_text=lambda u: calls.append(u) or LONG,
    )
    assert calls == ["https://example.test/news/1"]


def test_none_and_too_short_text_skip_the_item():
    texts = {"1": None, "2": "коротко", "3": LONG}
    result = collect_news(
        [item(1), item(2), item(3)],
        source="S",
        since=SINCE,
        article_text=lambda u: texts[u.rsplit("/", 1)[1]],
    )
    assert [r["url"] for r in result] == ["https://example.test/news/3"]


def test_single_page_failure_skips_item_but_not_the_batch():
    def loader(url):
        if url.endswith("/1"):
            raise ParserError("boom")
        return LONG

    result = collect_news([item(1), item(2)], source="S", since=SINCE, article_text=loader)
    assert [r["url"] for r in result] == ["https://example.test/news/2"]


def test_all_pages_failing_is_a_source_failure():
    def loader(url):
        raise ParserError("down")

    with pytest.raises(ParserError):
        collect_news([item(1), item(2)], source="S", since=SINCE, article_text=loader)


def test_no_candidates_means_no_failure_and_no_loader_calls():
    def loader(url):
        raise AssertionError("не должно вызываться")

    assert collect_news([], source="S", since=SINCE, article_text=loader) == []


def test_results_sorted_newest_first_regardless_of_load_order():
    a = RawItem("A", None, "https://example.test/a", "Wed, 21 Oct 2026 10:00:00 +0000", None)
    b = RawItem("B", None, "https://example.test/b", "Wed, 21 Oct 2026 11:00:00 +0000", None)
    result = collect_news(
        [a, b], source="S", since=SINCE, article_text=lambda u: LONG, fetch_workers=8
    )
    assert [r["title"] for r in result] == ["B", "A"]
