"""Роспатент, ИС «Поисковая платформа» (searchplatform.rospatent.gov.ru, API v0.2).

Ищем патентные документы России и СНГ (включая ЕАПВ), где упоминается молекула: по МНН,
кодам разработки и русской транслитерации МНН. Документация API:
https://online.rospatent.gov.ru/open-data/open-api («Описание функций API ИС Поисковая платформа»).

Ключ API (JWT) Роспатент выдаёт зарегистрированным пользователям. Радар берёт его только из
переменной окружения ROSPATENT_API_KEY и никуда не записывает: в кэш попадают запрос и ответ,
но не заголовки. Без ключа шаг пропускается, это видно в отчёте среза.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from collections.abc import Callable
from pathlib import Path

from app.radar.sources.http import Offline, is_cache_only, utc_now_iso

API = "https://searchplatform.rospatent.gov.ru/patsearch/v0.2"
DOC_URL = "https://searchplatform.rospatent.gov.ru/doc/{id}"
DATASETS = ["ru_since_1994", "cis"]
GRANTED_KINDS = {"B1", "B2", "C1", "C2"}  # выданные патенты на изобретение
TIMEOUT = 40


def api_key() -> str | None:
    key = os.environ.get("ROSPATENT_API_KEY", "").strip()
    return key or None


# Упрощённая транслитерация МНН на русский: по ней ищем в русских текстах патентов.
_TRANSLIT = [
    ("tion", "ция"),
    ("qu", "кв"),
    ("ph", "ф"),
    ("th", "т"),
    ("ch", "х"),
    ("sh", "ш"),
    ("ck", "к"),
    ("x", "кс"),
    ("y", "и"),
    ("w", "в"),
    ("j", "дж"),
    ("h", "г"),
    ("a", "а"),
    ("b", "б"),
    ("d", "д"),
    ("e", "е"),
    ("f", "ф"),
    ("g", "г"),
    ("i", "и"),
    ("k", "к"),
    ("l", "л"),
    ("m", "м"),
    ("n", "н"),
    ("o", "о"),
    ("p", "п"),
    ("r", "р"),
    ("s", "с"),
    ("t", "т"),
    ("u", "у"),
    ("v", "в"),
    ("z", "з"),
]


def translit_inn(name: str) -> str | None:
    n = (name or "").lower().strip()
    if not re.fullmatch(r"[a-z]{6,}", n):
        return None
    out, i = [], 0
    while i < len(n):
        if n[i] == "c":  # c перед e, i, y — «ц», иначе «к»
            out.append("ц" if i + 1 < len(n) and n[i + 1] in "eiy" else "к")
            i += 1
            continue
        for lat, cyr in _TRANSLIT:
            if n.startswith(lat, i):
                out.append(cyr)
                i += len(lat)
                break
        else:
            i += 1
    return "".join(out)


def build_query(names: list[str]) -> str | None:
    terms = []
    for n in names[:5]:
        n = n.strip()
        if len(re.sub(r"[^A-Za-z0-9]", "", n)) >= 4 and '"' not in n:
            terms.append(f'"{n}"')
    ru = translit_inn(names[0]) if names else None
    if ru:
        terms.append(f'"{ru}"')
    return " OR ".join(dict.fromkeys(terms)) or None


def _post(url: str, payload: dict, key: str) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "BiosborkaRadar/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 — фиксированный https
        return json.loads(r.read(20 * 1024 * 1024).decode("utf-8"))


def search(
    names: list[str],
    cache: Path | None,
    key: str | None = None,
    limit: int = 10,
    post: Callable[[str, dict, str], dict] | None = None,
) -> dict | None:
    """Патенты РФ и ЕАПВ, где упоминается молекула. None — нет ключа или нет запроса."""
    key = key or api_key()
    q = build_query(names)
    offline = is_cache_only()
    if not q or (not key and not offline):
        return None
    payload = {"q": q, "datasets": DATASETS, "limit": limit, "sort": "publication_date:desc"}
    path = None
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:32]
        path = cache / f"rospatent_{h}.json"
        if path.exists():
            stored = json.loads(path.read_text(encoding="utf-8"))
            return summarize(stored["body"], q, stored["fetched_at"])
    if offline:
        raise Offline("Нет сохранённого ответа Роспатента")
    body = (post or _post)(f"{API}/search", payload, key)
    fetched = utc_now_iso()
    if path is not None:  # в кэш — только запрос и ответ, без ключа
        path.write_text(
            json.dumps(
                {"payload": payload, "fetched_at": fetched, "body": body}, ensure_ascii=False
            ),
            encoding="utf-8",
        )
    return summarize(body, q, fetched)


def summarize(body: dict, q: str, fetched: str | None) -> dict:
    hits = []
    for h in body.get("hits", []):
        com = h.get("common", {})
        bib = h.get("biblio", {})
        lang = bib.get("ru") or bib.get("en") or {}
        holders = [
            p.get("name")
            for p in lang.get("patentee", []) or lang.get("applicant", [])
            if p.get("name")
        ]
        hits.append(
            {
                "id": h.get("id"),
                "url": DOC_URL.format(id=h.get("id")),
                "office": com.get("publishing_office"),
                "kind": com.get("kind"),
                "published": (com.get("publication_date") or "").replace(".", "-"),
                "filed": ((com.get("application") or {}).get("filing_date") or "").replace(
                    ".", "-"
                ),
                "title": lang.get("title") or (bib.get("en") or {}).get("title"),
                "holders": holders[:3],
                "granted": com.get("kind") in GRANTED_KINDS,
            }
        )
    ru_ea = [x for x in hits if x["office"] in ("RU", "EA")]
    return {
        "query": q,
        "total": int(body.get("total") or 0),
        "hits": hits[:10],
        "n_ru_ea": len(ru_ea),
        "n_granted": sum(1 for x in ru_ea if x["granted"]),
        "latest": ru_ea[0] if ru_ea else None,
        "fetched_at": fetched,
        "search_url": "https://searchplatform.rospatent.gov.ru/",
    }
