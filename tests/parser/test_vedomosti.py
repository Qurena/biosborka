import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.db.models import News
from app.parser import SOURCES, ParserError, common, parse_all, vedomosti
from app.parser.common import RawItem, parse_rss_items
from app.parser.vedomosti import FEEDS, is_relevant, load_article_text, parse_vedomosti_news

FIXTURES = Path(__file__).parent / "fixtures" / "vedomosti"
NOW = datetime(2026, 10, 21, 20, 0, tzinfo=UTC)
SINCE = datetime(2026, 10, 18, 0, 0, tzinfo=UTC)
BASE = "https://www.vedomosti.ru"

PAGES = {
    f"{BASE}/business/news/2026/10/21/1000001-demo-a": "article_full.html",
    f"{BASE}/politics/news/2026/10/21/1000002-demo-b": "article_short.html",
    f"{BASE}/business/articles/2026/10/21/1000005-demo-e": "article_paywall.html",
    f"{BASE}/business/news/2026/10/21/1000006-demo-f": "article_empty.html",
    f"{BASE}/finance/news/2026/10/21/1000011-demo-k": "article_lead.html",
}


@pytest.fixture(autouse=True)
def stable_env(monkeypatch):
    monkeypatch.setattr(common, "utcnow", lambda: NOW)
    monkeypatch.setattr(common, "ARTICLE_REQUEST_DELAY_SECONDS", 0)


@pytest.fixture
def site(monkeypatch):
    """Лента и страницы из fixtures; запросы фиксируются, реальной сети нет."""
    requested: list[str] = []

    def fake_fetch(url, **kwargs):
        requested.append(url)
        if url == FEEDS["news"]:
            return (FIXTURES / "feed_news_sample.xml").read_bytes()
        if url in PAGES:
            return (FIXTURES / PAGES[url]).read_bytes()
        raise ParserError(f"нет страницы {url}")

    monkeypatch.setattr(vedomosti, "fetch_feed", fake_fetch)
    return requested


def test_only_valid_articles_with_text_are_returned(site):
    items = parse_vedomosti_news(since=SINCE)
    assert [i["url"] for i in items] == [
        f"{BASE}/business/news/2026/10/21/1000001-demo-a",
        f"{BASE}/politics/news/2026/10/21/1000002-demo-b",
        f"{BASE}/finance/news/2026/10/21/1000011-demo-k",
    ]


def test_exactly_five_keys_and_source_and_types(site):
    for i in parse_vedomosti_news(since=SINCE):
        assert set(i) == {"title", "text", "source", "url", "published_at"}
        assert i["source"] == "Ведомости"
        assert i["published_at"].utcoffset() == timedelta(0)
        assert i["text"].strip() and i["title"].strip()


def test_text_is_article_body_without_ads(site):
    first = parse_vedomosti_news(since=SINCE)[0]
    assert first["text"] == (
        "Первый абзац статьи с ссылкой на человека и «кавычками».\n\n"
        "Второй абзац с переносом строки.\n\n"
        "Третий абзац, последний."
    )
    assert first["published_at"] == datetime(2026, 10, 21, 18, 11, 26, tzinfo=UTC)


def test_article_text_wins_over_rss_description(site):
    last = parse_vedomosti_news(since=SINCE)[-1]
    assert last["text"].startswith("Текст статьи про банки")
    assert "Короткий анонс" not in last["text"]


def test_excluded_categories_pages_are_never_requested(site):
    parse_vedomosti_news(since=SINCE)
    assert not any("1000003" in u or "1000004" in u or "1000008" in u for u in site)


def test_duplicate_url_is_fetched_once(site):
    parse_vedomosti_news(since=SINCE)
    assert site.count(f"{BASE}/business/news/2026/10/21/1000001-demo-a") == 1


def test_skip_reasons_are_logged(site, caplog):
    with caplog.at_level(logging.INFO, logger="app.parser"):
        parse_vedomosti_news(since=SINCE)
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("vedomosti"))
    assert line.startswith("vedomosti/news:")
    for part in (
        "прочитано=11",
        "возвращено=3",
        "старше_since=1",
        "тематика=2",
        "дубли=1",
        "нет_текста_статьи=2",
        "ошибка_страницы=2",
    ):
        assert part in line


def test_items_can_be_passed_to_news_model(site):
    for i in parse_vedomosti_news(since=SINCE):
        assert News(**i).url == i["url"]


def test_default_feed_is_news(site):
    parse_vedomosti_news(since=SINCE)
    assert site[0] == "https://www.vedomosti.ru/rss/news.xml"


def test_other_feed_can_be_selected(monkeypatch):
    seen = []

    def fake_fetch(url, **kwargs):
        seen.append(url)
        return b'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>'

    monkeypatch.setattr(vedomosti, "fetch_feed", fake_fetch)
    assert parse_vedomosti_news(since=SINCE, feed="business") == []
    assert seen == [FEEDS["business"]]


def test_unknown_feed_and_naive_since_raise_value_error(site):
    with pytest.raises(ValueError):
        parse_vedomosti_news(since=SINCE, feed="nope")
    with pytest.raises(ValueError):
        parse_vedomosti_news(since=datetime(2026, 10, 18))
    assert site == []


def test_feed_download_failure_is_parser_error(monkeypatch):
    def fail(url, **kwargs):
        raise ParserError("down")

    monkeypatch.setattr(vedomosti, "fetch_feed", fail)
    with pytest.raises(ParserError):
        parse_vedomosti_news(since=SINCE)


def test_bad_feed_xml_is_parser_error(monkeypatch):
    monkeypatch.setattr(vedomosti, "fetch_feed", lambda url, **kw: b"<html>blocked</html>")
    with pytest.raises(ParserError):
        parse_vedomosti_news(since=SINCE)


def test_all_pages_unavailable_is_source_failure(monkeypatch):
    def fake_fetch(url, **kwargs):
        if url == FEEDS["news"]:
            return (FIXTURES / "feed_news_sample.xml").read_bytes()
        raise ParserError("страницы недоступны")

    monkeypatch.setattr(vedomosti, "fetch_feed", fake_fetch)
    with pytest.raises(ParserError):
        parse_vedomosti_news(since=SINCE)


def test_fixture_feed_has_no_descriptions_for_most_items():
    raw = parse_rss_items((FIXTURES / "feed_news_sample.xml").read_bytes())
    assert len(raw) == 11
    assert sum(1 for r in raw if r.description) == 1


@pytest.mark.parametrize(
    "category, expected",
    [
        ("Бизнес / ТЭК", True),
        ("Экономика / Макроэкономика и бюджет ", True),
        ("Финансы / Банки", True),
        ("Инвестиции / Эмитенты", True),
        ("Технологии", True),
        ("Политика / Международные отношения", True),
        ("Политика / Власть", True),
        ("Политика", True),
        (None, True),
        ("", True),
        ("Общество", False),
        ("  ОБЩЕСТВО / Происшествия ", False),
        ("Стиль жизни / Спорт", False),
        ("Стиль жизни / Культура", False),
        ("Политика / Армия и спецслужбы", False),
    ],
)
def test_category_filter(category, expected):
    assert is_relevant(RawItem("t", None, "l", "p", category)) is expected


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.test/a",
        "https://vedomosti.ru.evil.example.test/a",
        "https://notvedomosti.ru/a",
        "ftp://www.vedomosti.ru/a",
        "not a url",
    ],
)
def test_article_loader_refuses_foreign_hosts(url, site):
    with pytest.raises(ParserError):
        load_article_text(url)
    assert site == []


def test_article_loader_accepts_main_domain_and_subdomains(monkeypatch):
    page = '<div class="article-boxes-list"><p class="box-paragraph__text">Текст.</p></div>'
    monkeypatch.setattr(vedomosti, "fetch_feed", lambda url, **kw: page.encode("utf-8"))
    for url in ("https://vedomosti.ru/a", "https://www.vedomosti.ru/a"):
        assert load_article_text(url) == "Текст."


def test_registry_contains_both_sources_and_parse_all_isolates_failures(monkeypatch):
    assert {"kommersant", "vedomosti"} <= set(SOURCES)

    def failing(*, since=None):
        raise ParserError("down")

    monkeypatch.setattr(
        "app.parser.SOURCES",
        {"vedomosti": failing, "kommersant": lambda *, since=None: [{"ok": 1}]},
    )
    result = parse_all(since=SINCE)
    assert result["vedomosti"] == [] and result["kommersant"] == [{"ok": 1}]
