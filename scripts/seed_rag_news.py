"""Load a local RAG experiment corpus from RSS snapshots or an existing JSONL file.

This is a sandbox loader, not the team's production parser. Only actual RSS
titles and descriptions are stored; no generated news or full-article scraping.
"""

import argparse
import json
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from dotenv import load_dotenv
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.db.models import News

ROOT = Path(__file__).resolve().parents[1]
FEEDS = (
    ("kommersant-economics", "Коммерсантъ", "https://www.kommersant.ru/rss/section-economics.xml"),
    ("kommersant-business", "Коммерсантъ", "https://www.kommersant.ru/rss/section-business.xml"),
    ("cbr-press", "Банк России", "https://www.cbr.ru/rss/RssPress"),
)
FIELDS = {"title", "text", "source", "url", "published_at"}


class PlainText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in {"script", "style"}:
            self.skip += 1
        elif tag in {"p", "br", "div", "li"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1
        elif tag in {"p", "div", "li"}:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def clean(value: str) -> str:
    parser = PlainText()
    parser.feed(value)
    return " ".join("".join(parser.parts).split())


def normalize_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username:
        raise ValueError("Invalid news URL")
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def parse_feed(raw: bytes, source: str, since: datetime, now: datetime) -> tuple[list, Counter]:
    if since.utcoffset() is None or now.utcoffset() is None:
        raise ValueError("Use timezone-aware date boundaries")
    if len(raw) > 2_000_000 or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Oversized RSS or forbidden XML declarations")
    items = ET.fromstring(raw).findall(".//item")
    stats = Counter(read=len(items))
    output, seen = [], set()
    for item in items:
        try:
            title = clean(item.findtext("title", ""))
            description = clean(item.findtext("description", ""))
            url = normalize_url(item.findtext("link", ""))
            published = parsedate_to_datetime(item.findtext("pubDate", ""))
            if published.utcoffset() is None or not title or not description:
                raise ValueError("Missing required news data")
            published = published.astimezone(UTC)
            if not since <= published <= now:
                stats["outside_window"] += 1
                continue
            if url in seen:
                stats["duplicate"] += 1
                continue
            seen.add(url)
            output.append(
                dict(title=title, text=description, source=source, url=url, published_at=published)
            )
        except (ValueError, TypeError, IndexError):
            stats["invalid"] += 1
    stats["valid"] = len(output)
    return output, stats


def read_jsonl(path: Path) -> list[dict]:
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if set(item) != FIELDS:
            raise ValueError("JSONL rows must contain exactly the five parser fields")
        item["published_at"] = datetime.fromisoformat(item["published_at"])
        if item["published_at"].utcoffset() is None:
            raise ValueError("JSONL dates must include timezone")
        item["url"] = normalize_url(item["url"])
        if any(
            not isinstance(item[key], str) or not item[key].strip()
            for key in ("title", "text", "source", "url")
        ):
            raise ValueError("Empty or invalid news fields")
        items.append(item)
    return items


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Reuse saved JSONL without network access")
    parser.add_argument("--limit", type=int, default=80)
    parser.add_argument("--min-items", type=int, default=40)
    parser.add_argument("--hours", type=int, default=72)
    args = parser.parse_args()
    if not 1 <= args.min_items <= args.limit <= 500 or args.hours < 1:
        parser.error("Require 1 <= min-items <= limit <= 500 and positive hours")
    output_dir = ROOT / "data" / "rag-corpus"
    output_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    manifest = {"collected_at": now.isoformat(), "content": "RSS descriptions, not full articles"}
    if args.input:
        items = read_jsonl(args.input)
        manifest["input_jsonl"] = str(args.input)
    else:
        items, reports = [], []
        since = now - timedelta(hours=args.hours)
        manifest["since"] = since.isoformat()
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            for name, source, url in FEEDS:
                with client.stream("GET", url) as response:
                    response.raise_for_status()
                    chunks, size = [], 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > 2_000_000:
                            raise ValueError("RSS response exceeds size limit")
                        chunks.append(chunk)
                raw = b"".join(chunks)
                (output_dir / f"{name}.xml").write_bytes(raw)
                rows, stats = parse_feed(raw, source, since, now)
                items.extend(rows)
                reports.append(dict(feed=url, source=source, **stats))
        manifest["feeds"] = reports
    unique = {}
    for item in items:
        unique.setdefault(item["url"], item)
    items = sorted(unique.values(), key=lambda item: item["published_at"], reverse=True)[
        : args.limit
    ]
    if len(items) < args.min_items:
        raise RuntimeError(f"Only {len(items)} valid real items; need {args.min_items}")
    serialized = [dict(item, published_at=item["published_at"].isoformat()) for item in items]
    corpus_path = output_dir / "news.jsonl"
    corpus_path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in serialized),
        encoding="utf-8",
    )
    load_dotenv(ROOT / ".env", override=False)
    settings = get_settings()
    engine = create_engine(settings.database_url)
    with engine.begin() as connection:
        if connection.scalar(select(func.current_database())) != "alpha_hack_rag":
            raise RuntimeError("Sandbox loader only writes to the alpha_hack_rag database")
        result = connection.execute(
            insert(News)
            .values(items)
            .on_conflict_do_nothing(index_elements=["url"])
            .returning(News.id)
        )
        inserted = len(result.all())
        total = connection.scalar(select(func.count()).select_from(News))
    engine.dispose()
    manifest.update(
        selected=len(items),
        inserted=inserted,
        total_news=total,
        sources=dict(Counter(item["source"] for item in items)),
        oldest=items[-1]["published_at"].isoformat(),
        newest=items[0]["published_at"].isoformat(),
    )
    # Replaying a snapshot must not erase its original feed provenance.
    manifest_path = output_dir / "manifest.json"
    if not args.input or not manifest_path.exists():
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    (output_dir / "last-load.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
