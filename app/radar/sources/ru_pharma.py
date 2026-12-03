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


# Ключевые слова заболевания → коды МКБ-10 (от частного к общему). Таблица проверяется
# первой: Open Targets для многих болезней не даёт прямой ссылки на МКБ, а подъём к
# родительской болезни давал неверные коды (лёгочная гипертензия превращалась в I10).
# Общие формулировки («solid tumors», «healthy volunteers») кода не получают.
ICD_KEYWORDS: list[tuple[str, list[str]]] = [
    (r"prostat", ["C61"]),
    (r"triple[- ]negative breast|her2.{0,12}breast|breast (cancer|carcinoma|neoplasm)", ["C50"]),
    (
        r"non[- ]small[- ]cell lung|\bnsclc\b|small[- ]cell lung|"
        r"lung (cancer|carcinoma|adenocarcinoma)",
        ["C34"],
    ),
    (r"colorectal|colon (cancer|carcinoma)|rectal (cancer|carcinoma)", ["C18", "C19", "C20"]),
    (r"pancrea\w* (cancer|carcinoma|adenocarcinoma|ductal)", ["C25"]),
    (r"biliary tract|cholangiocarcinoma|gallbladder (cancer|carcinoma)", ["C22", "C23", "C24"]),
    (r"hepatocellular|\bhcc\b|liver (cancer|carcinoma)", ["C22"]),
    (
        r"gastroesophageal|gastric (cancer|carcinoma|adenocarcinoma)|stomach (cancer|neoplasm)",
        ["C16"],
    ),
    (r"esophag\w* (cancer|carcinoma|squamous)|metastatic esophageal", ["C15"]),
    (r"head and neck", ["C76"]),
    (r"ovarian|fallopian tube", ["C56", "C57"]),
    (r"endometri\w* (cancer|carcinoma|neoplasm)", ["C54"]),
    (r"cervical (cancer|carcinoma)", ["C53"]),
    (r"renal cell|kidney (cancer|carcinoma)", ["C64"]),
    (r"bladder|urothelial", ["C67"]),
    (r"melanoma", ["C43"]),
    (r"cutaneous squamous|basal cell carcinoma", ["C44"]),
    (r"glioblastoma|glioma", ["C71"]),
    (r"soft tissue sarcoma|ewing sarcoma|osteosarcoma", ["C49", "C40", "C41"]),
    (r"multiple myeloma", ["C90"]),
    (r"acute myeloid leuk", ["C92"]),
    (r"acute lymphoblastic leuk", ["C91"]),
    (r"chronic lymphocytic leuk", ["C91"]),
    (r"chronic myeloid leuk", ["C92"]),
    (r"diffuse large b|\bdlbcl\b", ["C83"]),
    (r"follicular lymphoma", ["C82"]),
    (r"hodgkin", ["C81"]),
    (r"myelodysplastic", ["D46"]),
    (r"polycythemia vera", ["D45"]),
    (r"myelofibrosis", ["D47", "D75"]),
    (r"essential thrombocyth", ["D47"]),
    (r"obesity|overweight|weight management", ["E66"]),
    (r"type 2 diabetes|diabetes mellitus, type 2", ["E11"]),
    (r"type 1 diabetes", ["E10"]),
    (r"diabetic macular edema|\bdme\b", ["H36", "E11"]),
    (r"geographic atrophy|macular degeneration", ["H35"]),
    (r"retinitis pigmentosa", ["H35"]),
    (r"atopic dermatitis", ["L20"]),
    (r"psoriasis", ["L40"]),
    (r"cutaneous lupus", ["L93"]),
    (r"lupus nephritis|systemic lupus|systematic lupus", ["M32"]),
    (r"rheumatoid arthritis", ["M05", "M06"]),
    (r"ankylosing spondylitis", ["M45"]),
    (r"polymyalgia rheumatica", ["M35"]),
    (r"gout|hyperuricemia", ["M10", "E79"]),
    (r"ulcerative colitis", ["K51"]),
    (r"crohn", ["K50"]),
    (r"asthma", ["J45"]),
    (r"chronic obstructive pulmonary|pulmonary disease, chronic obstructive|\bcopd\b", ["J44"]),
    (r"idiopathic pulmonary fibrosis|\bipf\b", ["J84"]),
    (r"pulmonary (arterial )?hypertension", ["I27"]),
    (r"heart failure", ["I50"]),
    (r"atrial fibrillation", ["I48"]),
    (r"hypertension", ["I10"]),
    (r"alzheimer", ["G30"]),
    (r"parkinson", ["G20"]),
    (r"amyotrophic lateral sclerosis|\bals\b", ["G12"]),
    (r"multiple sclerosis", ["G35"]),
    (r"friedreich", ["G11"]),
    (r"muscular dystrophy", ["G71"]),
    (r"major depressive|depressive disorder|depression", ["F32", "F33"]),
    (r"schizophren", ["F20"]),
    (r"\bhiv\b|hiv-1", ["B20", "B21", "B22", "B23", "B24"]),
    (r"chronic hepatitis b|hepatitis b", ["B18"]),
    (r"hepatitis c", ["B18"]),
    (r"\brsv\b|respiratory syncytial", ["J21", "J12"]),
    (r"influenza", ["J10", "J11"]),
    (r"pneumococcal|pneumonia", ["J13", "J18"]),
    (r"malaria", ["B50", "B54"]),
    (r"herpes simplex", ["B00"]),
    (r"iga nephropathy", ["N02"]),
    (r"autoimmune hemolytic anemia", ["D59"]),
    (r"amyloid", ["E85"]),
    (r"androgenetic alopecia", ["L64"]),
    (r"cirrho", ["K74"]),
]


def keyword_icd(condition: str) -> list[str]:
    text = condition.lower()
    for pattern, codes in ICD_KEYWORDS:
        if re.search(pattern, text):
            return codes
    return []


def disease_icd(condition: str, cache: Path | None) -> list[str]:
    """Коды МКБ-10 заболевания: сначала таблица ключевых слов, затем прямые ссылки Open Targets."""
    codes = keyword_icd(condition)
    if codes:
        return codes
    condition = re.sub(r"\(.*?\)", "", condition).strip()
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
