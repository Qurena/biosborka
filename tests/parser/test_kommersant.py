import logging
import urllib.error
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db.models import News
from app.parser import ParserError, common, kommersant, parse_all
from app.parser.common import (
    RawItem,
    clean_text,
    fetch_feed,
    normalize_url,
    parse_pub_date,
    parse_rss_items,
    resolve_since,
)

FIXTURE = Path(__file__).parent / "fixtures" / "kommersant_economics_sample.xml"
NOW = datetime(2026, 10, 21, 20, 0, tzinfo=UTC)
SINCE = datetime(2026, 10, 18, 0, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    monkeypatch.setattr(common, "utcnow", lambda: NOW)


@pytest.fixture
def feed(monkeypatch):
    """Подменяет сетевую загрузку сохранённой лентой: реальных запросов нет."""
    monkeypatch.setattr(kommersant, "fetch_feed", lambda url: FIXTURE.read_bytes())


def test_returns_exactly_five_keys_with_types(feed):
    items = kommersant.parse_kommersant_news(since=SINCE)
    assert items
    for item in items:
        assert set(item) == {"title", "text", "source", "url", "published_at"}
        assert item["source"] == "Коммерсантъ"
        assert isinstance(item["published_at"], datetime)
        assert item["published_at"].utcoffset() == timedelta(0)


def test_filters_and_dedup_leave_only_valid_items(feed):
    items = kommersant.parse_kommersant_news(since=SINCE)
    assert [i["url"] for i in items] == [
        "https://www.kommersant.ru/doc/1000001",
        "https://www.kommersant.ru/doc/1000002?page=2",
    ]


def test_sorted_newest_first(feed):
    dates = [i["published_at"] for i in kommersant.parse_kommersant_news(since=SINCE)]
    assert dates == sorted(dates, reverse=True)


def test_html_entities_and_whitespace_are_cleaned(feed):
    first, second = kommersant.parse_kommersant_news(since=SINCE)
    assert first["title"] == "Демо-заголовок один // Демо-подзаголовок"
    assert first["text"] == "Первое описание с «кавычками» и ."
    assert second["title"] == "Демо-заголовок два"
    assert second["text"] == "Второе описание с HTML. Вторая строка."


def test_pubdate_with_offset_converted_to_utc(feed):
    first = kommersant.parse_kommersant_news(since=SINCE)[0]
    assert first["published_at"] == datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
    assert parse_pub_date("Wed, 21 Oct 2026 15:00:00 +0300") == parse_pub_date(
        "Wed, 21 Oct 2026 12:00:00 +0000"
    )


@pytest.mark.parametrize(
    "bad", [None, "", "  ", "вчера", "21.10.2026", "Wed, 21 Oct 2026 12:00:00 -0000"]
)
def test_missing_or_invalid_date_is_not_invented(bad):
    assert parse_pub_date(bad) is None


def test_since_boundary_is_inclusive(feed):
    boundary = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
    urls = [i["url"] for i in kommersant.parse_kommersant_news(since=boundary)]
    assert urls == ["https://www.kommersant.ru/doc/1000001"]
    after = boundary + timedelta(seconds=1)
    assert kommersant.parse_kommersant_news(since=after) == []


def test_since_with_other_timezone_is_accepted(feed):
    msk = timezone(timedelta(hours=3))
    since = datetime(2026, 10, 18, 3, 0, tzinfo=msk)
    assert len(kommersant.parse_kommersant_news(since=since)) == 2


def test_naive_since_raises_value_error(feed):
    with pytest.raises(ValueError):
        kommersant.parse_kommersant_news(since=datetime(2026, 10, 18))


def test_default_window_is_72_hours():
    assert resolve_since(None) == NOW - timedelta(hours=72)


def test_skip_reasons_are_logged(feed, caplog):
    with caplog.at_level(logging.INFO, logger="app.parser"):
        kommersant.parse_kommersant_news(since=SINCE)
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("kommersant"))
    assert "прочитано=9" in line and "возвращено=2" in line
    parts = ("поле=1", "url=1", "дата=1", "будущая=1", "старше_since=1", "тематика=1", "дубли=1")
    for part in parts:
        assert part in line


def test_items_can_be_passed_to_news_model(feed):
    for item in kommersant.parse_kommersant_news(since=SINCE):
        news = News(**item)
        assert news.url == item["url"]


def test_empty_valid_feed_returns_empty_list(monkeypatch):
    empty = b'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>'
    monkeypatch.setattr(kommersant, "fetch_feed", lambda url: empty)
    assert kommersant.parse_kommersant_news(since=SINCE) == []


@pytest.mark.parametrize(
    "payload",
    [b"<html>not rss</html>", b"<rss><channel>", b"", b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>'],
)
def test_bad_xml_raises_parser_error(monkeypatch, payload):
    monkeypatch.setattr(kommersant, "fetch_feed", lambda url: payload)
    with pytest.raises(ParserError):
        kommersant.parse_kommersant_news(since=SINCE)


def test_parser_error_is_runtime_error():
    assert issubclass(ParserError, RuntimeError)


def test_feed_with_bom_is_parsed():
    assert len(parse_rss_items(b"\xef\xbb\xbf" + FIXTURE.read_bytes())) == 9


def test_normalize_url():
    assert (
        normalize_url("HTTPS://WWW.Example.com/a/b?id=1&utm_source=x&UTM_medium=y#frag")
        == "https://www.example.com/a/b?id=1"
    )
    assert normalize_url("/doc/1", "https://www.kommersant.ru/rss/x.xml") == (
        "https://www.kommersant.ru/doc/1"
    )
    for bad in (None, "", "  ", "javascript:alert(1)", "ftp://x/y", "https:///nohost"):
        assert normalize_url(bad) is None


def test_clean_text():
    assert clean_text("<p>a&nbsp;b</p>\n<script>x()</script>  c") == "a b c"
    assert clean_text(None) == ""


def test_category_filter_keeps_items_without_category():
    assert kommersant.is_relevant(RawItem("t", "d", "l", "p", None))
    assert kommersant.is_relevant(RawItem("t", "d", "l", "p", " ЭКОНОМИКА "))
    assert not kommersant.is_relevant(RawItem("t", "d", "l", "p", "Спорт"))


# --- загрузка: без реальной сети -------------------------------------------------


class _Response:
    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return self._body if n < 0 else self._body[:n]


def test_fetch_retries_then_fails_with_parser_error(monkeypatch):
    calls = []

    def boom(request, timeout):
        calls.append(timeout)
        raise urllib.error.URLError("down")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    sleeps = []
    with pytest.raises(ParserError):
        fetch_feed("https://example.test/rss", attempts=3, sleep=sleeps.append)
    assert len(calls) == 3 and calls[0] == common.HTTP_TIMEOUT_SECONDS
    assert len(sleeps) == 2


def test_fetch_sends_wildcard_accept_header(monkeypatch):
    seen = {}

    def capture(request, timeout):
        seen["accept"] = request.get_header("Accept")
        seen["agent"] = request.get_header("User-agent")
        return _Response(b"<rss/>")

    monkeypatch.setattr("urllib.request.urlopen", capture)
    fetch_feed("https://example.test/rss", sleep=lambda s: None)
    assert seen["accept"] == "*/*" and seen["agent"] == common.USER_AGENT


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://example.test/rss", "example.test/rss"]
)
def test_fetch_refuses_non_http_schemes(url):
    with pytest.raises(ParserError):
        fetch_feed(url, sleep=lambda s: None)


def test_fetch_http_error_is_parser_error(monkeypatch):
    def boom(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 503, "unavailable", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", boom)
    with pytest.raises(ParserError):
        fetch_feed("https://example.test/rss", attempts=1, sleep=lambda s: None)


def test_fetch_recovers_after_transient_error(monkeypatch):
    state = {"n": 0}

    def flaky(request, timeout):
        state["n"] += 1
        if state["n"] == 1:
            raise TimeoutError("slow")
        return _Response(b"<rss/>")

    monkeypatch.setattr("urllib.request.urlopen", flaky)
    assert fetch_feed("https://example.test/rss", sleep=lambda s: None) == b"<rss/>"


def test_fetch_rejects_oversized_response(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda r, timeout: _Response(b"x" * 11))
    with pytest.raises(ParserError):
        fetch_feed("https://example.test/rss", max_bytes=10, sleep=lambda s: None)


def test_parse_all_isolates_source_failure(monkeypatch):
    def failing(*, since=None):
        raise ParserError("down")

    monkeypatch.setattr(
        "app.parser.SOURCES", {"broken": failing, "kommersant": lambda *, since=None: [{"x": 1}]}
    )
    result = parse_all(since=SINCE)
    assert result["broken"] == [] and result["kommersant"] == [{"x": 1}]
