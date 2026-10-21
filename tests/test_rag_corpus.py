from datetime import UTC, datetime

import pytest

from scripts.seed_rag_news import normalize_url, parse_feed

NOW = datetime(2026, 10, 21, 14, tzinfo=UTC)
SINCE = datetime(2026, 10, 21, 12, tzinfo=UTC)


def test_real_rss_description_timezone_boundary_and_dedup():
    item = """<item><title>Название</title><description>&lt;p&gt;Текст &amp;amp; детали&lt;/p&gt;
    </description><link>https://example.test/news?id=5&amp;utm_source=x#top</link>
    <pubDate>Wed, 21 Oct 2026 15:00:00 +0300</pubDate></item>"""
    rows, stats = parse_feed(
        f"<rss><channel>{item}{item}</channel></rss>".encode(), "RSS", SINCE, NOW
    )
    assert len(rows) == 1
    assert rows[0]["text"] == "Текст & детали"
    assert rows[0]["url"] == "https://example.test/news?id=5"
    assert rows[0]["published_at"] == SINCE
    assert stats["duplicate"] == 1


def test_missing_description_and_naive_dates_are_not_fabricated():
    raw = b"""<rss><item><title>X</title><link>https://example.test/a</link>
    <pubDate>Wed, 21 Oct 2026 15:00:00</pubDate></item></rss>"""
    rows, stats = parse_feed(raw, "RSS", SINCE, NOW)
    assert not rows
    assert stats["invalid"] == 1
    with pytest.raises(ValueError):
        parse_feed(raw, "RSS", SINCE.replace(tzinfo=None), NOW)


def test_unsafe_urls_and_xml_entities_are_rejected():
    with pytest.raises(ValueError):
        normalize_url("javascript:alert(1)")
    with pytest.raises(ValueError):
        parse_feed(b'<!DOCTYPE rss [<!ENTITY x "text">]><rss/>', "RSS", SINCE, NOW)
