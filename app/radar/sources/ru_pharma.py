"""Российские открытые источники: реестр предельных цен ЖНВЛП и клинические рекомендации.

Реестр цен (pots.minzdrav.gov.ru) открыт без капчи и ищется по МНН обычным запросом. Запись
о предельной цене есть только у препарата, зарегистрированного в России, и содержит номер
регистрационного удостоверения, поэтому реестр одновременно подтверждает регистрацию и даёт
цену упаковки. Клинические рекомендации (apicr.minzdrav.gov.ru) отдают список с кодами МКБ.
Заболевание кандидата переводится в код МКБ через Open Targets.

Запросы идут по одному на вещество и кэшируются. Поиск ГРЛС закрыт капчей и не используется.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.parse
from pathlib import Path

from app.radar.sources.extra import OT, _post_cached
from app.radar.sources.http import fetch, get_json, utc_now_iso

POTS = "https://pots.minzdrav.gov.ru/public_price_limits"
CR_API = "https://apicr.minzdrav.gov.ru/api.ashx?op=GetJsonClinrecs"
CR_PAGE = "https://cr.minzdrav.gov.ru/view-cr/"
PAUSE_SECONDS = 1.0


def _text_cached(url: str, cache: Path | None) -> tuple[str, str]:
    """HTML-страница с кэшем: повторная сборка читает тот же ответ."""
    path = None
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        path = cache / f"ru_{hashlib.sha256(url.encode()).hexdigest()[:32]}.json"
        if path.exists():
            stored = json.loads(path.read_text(encoding="utf-8"))
            return stored["body"], stored["fetched_at"]
    body = fetch(url, attempts=2).decode("utf-8", errors="replace")
    fetched = utc_now_iso()
    if path is not None:
        path.write_text(
            json.dumps({"url": url, "fetched_at": fetched, "body": body}, ensure_ascii=False),
            encoding="utf-8",
        )
    time.sleep(PAUSE_SECONDS)  # бережная нагрузка на государственный сайт
    return body, fetched


def _num(s: str | None) -> float | None:
    if not s:
        return None
    s = s.replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_pots(page: str) -> list[dict]:
    """Строки таблицы реестра предельных цен в записи."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        t = html.unescape(re.sub(r"<[^>]+>", " ", row))
        t = re.sub(r"\s+", " ", t).strip()
        if "Номер реестровой записи" not in t:
            continue
        price = re.search(r"Предельная цена руб\. без НДС:\s*([\d\s\xa0]+(?:,\d+)?)", t)
        out.append(
            {
                "trade_name": t.split("Номер реестровой")[0].strip(),
                "mnn": (re.search(r"МНН:\s*(.*?)\s*Владелец", t) or [None, None])[1],
                "form": (re.search(r"упаковка \(полная\):\s*(.*?)\s*МНН:", t) or [None, None])[1],
                "owner": (
                    re.search(
                        r"Выпускающий контроль:\s*(.*?)(?:,\s*Россия|\s*-\s|;|\.Предельная)", t
                    )
                    or [None, None]
                )[1],
                "price_rub": _num(price.group(1)) if price else None,
                "reg_number": (re.search(r"Номер РУ:\s*(\S+)", t) or [None, None])[1],
                "price_date": re.sub(
                    r"\s*Д$",
                    "",
                    (
                        re.search(r"Дата регистрации цены:\s*(.*?)\s*(?:Номер РУ|$)", t)
                        or [None, ""]
                    )[1]
                    or "",
                )
                or None,
            }
        )
    return out


def pots_url(mnn_ru: str) -> str:
    return (
        POTS + "?" + urllib.parse.urlencode({"q[mnn_or_inn_ru_name_cont]": mnn_ru, "per_page": 100})
    )


def price_register(mnn_ru: str, cache: Path | None) -> dict:
    """Записи реестра цен по МНН. Пустой ответ значит: в перечне ЖНВЛП с ценой нет."""
    url = pots_url(mnn_ru)
    page, fetched = _text_cached(url, cache)
    recs = [r for r in parse_pots(page) if (r["mnn"] or "").lower().startswith(mnn_ru.lower()[:6])]
    prices = [r["price_rub"] for r in recs if r["price_rub"]]
    return {
        "query": mnn_ru,
        "url": url,
        "fetched_at": fetched,
        "n_records": len(recs),
        "registered": bool(recs),
        "reg_numbers": sorted({r["reg_number"] for r in recs if r["reg_number"]}),
        "price_min_rub": min(prices) if prices else None,
        "price_max_rub": max(prices) if prices else None,
        "records": recs[:12],
    }


def clinrecs(cache: Path | None) -> list[dict]:
    body, _ = get_json(CR_API, cache)
    return body if isinstance(body, list) else []


def disease_icd(condition: str, cache: Path | None) -> list[str]:
    """Коды МКБ-10 заболевания через Open Targets (поиск болезни и её перекрёстные ссылки)."""
    hit = _post_cached(
        OT,
        {
            "query": 'query($q:String!){search(queryString:$q,entityNames:["disease"],'
            "page:{index:0,size:1}){hits{id name}}}",
            "variables": {"q": condition},
        },
        cache,
    )
    hits = ((hit.get("data") or {}).get("search") or {}).get("hits") or []
    if not hits:
        return []
    d = _post_cached(
        OT,
        {
            "query": "query($id:String!){disease(efoId:$id){dbXRefs}}",
            "variables": {"id": hits[0]["id"]},
        },
        cache,
    )
    refs = ((d.get("data") or {}).get("disease") or {}).get("dbXRefs") or []
    codes = []
    for r in refs:
        m = re.match(r"ICD10(?:CM)?:([A-Z]\d{2})", r)
        if m and m.group(1) not in codes:
            codes.append(m.group(1))
    return codes


def _ms_date(v) -> str:
    """«/Date(1604523600000)/» → «2020-11-05»."""
    m = re.search(r"(\d{10,13})", str(v or ""))
    if not m:
        return ""
    from datetime import UTC, datetime

    return datetime.fromtimestamp(int(m.group(1)) / 1000, UTC).date().isoformat()


def guidelines_for(icd: list[str], recs: list[dict]) -> list[dict]:
    """Действующие клинические рекомендации, где встречается тот же трёхзначный код МКБ."""
    want = {c[:3] for c in icd}
    out = []
    for r in recs:
        codes = {str(m)[:3].upper() for m in r.get("Mkb") or []}
        if want & codes:
            out.append(
                {
                    "id": r.get("id"),
                    "name": r.get("name"),
                    "published": _ms_date(r.get("publish_date")),
                    "url": CR_PAGE + str(r.get("id")),
                    "icd": sorted(want & codes),
                }
            )
    out.sort(key=lambda x: x["published"], reverse=True)
    return out[:6]
