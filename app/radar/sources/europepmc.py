"""Europe PMC (открытый REST API без ключа): сколько публикаций упоминают молекулу и какие
статьи самые свежие. Ищем по МНН и кодам разработки в кавычках."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlencode

from app.radar.sources.http import get_json

API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def query_for(aliases: list[str]) -> str | None:
    terms = []
    for a in aliases:
        a = a.strip()
        if len(re.sub(r"[^A-Za-z0-9]", "", a)) >= 4 and not re.search(r"[Ѐ-鿿]", a):
            terms.append(f'"{a}"')
    return " OR ".join(terms[:5]) or None


def publications(aliases: list[str], cache: Path | None, fetch=get_json, top: int = 3) -> dict:
    q = query_for(aliases)
    if not q:
        return {"query": None, "count": 0, "items": []}
    params = {
        "query": q,
        "format": "json",
        "pageSize": top,
        "resultType": "lite",
        "sort": "P_PDATE_D desc",
    }
    body, fetched = fetch(f"{API}?{urlencode(params)}", cache)
    items = []
    for r in (body.get("resultList") or {}).get("result", [])[:top]:
        src, rid = r.get("source"), r.get("id")
        journal = r.get("journalTitle") or r.get("bookOrReportDetails")
        items.append(
            {
                "title": r.get("title"),
                "journal": journal,
                "date": r.get("firstPublicationDate") or r.get("pubYear"),
                "url": f"https://europepmc.org/article/{src}/{rid}" if src and rid else None,
            }
        )
    return {
        "query": q,
        "count": int(body.get("hitCount") or 0),
        "items": items,
        "fetched_at": fetched,
        "search_url": f"https://europepmc.org/search?{urlencode({'query': q})}",
    }
