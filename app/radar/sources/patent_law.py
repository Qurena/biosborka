"""Изменения патентного права и порядка патентования в России.

Источники открыты без капчи:
- официальный портал правовой информации (publication.pravo.gov.ru): нормативные акты, поиск
  по словам в названии;
- новости Евразийского патентного ведомства: только записи о правилах, пошлинах,
  законах, экспертизе и лекарствах, без мероприятий и лекций.

Сайт Роспатента из нашей сети не отвечает. ФИПС отклоняет автоматические запросы (ответ 403),
поэтому его новости не читаем: приказы Роспатента и так приходят с портала правовой информации.
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse

from app.radar.sources.http import fetch

PRAVO_API = "http://publication.pravo.gov.ru/api/Documents"
PRAVO_DOC = "http://publication.pravo.gov.ru/document/"
# Поиск портала ищет целые слова, поэтому формы слова перечислены отдельно.
# «Патент» отдельно не ищем: так называется разрешение мигрантам на работу.
PRAVO_QUERIES = [
    "изобретение",
    "изобретения",
    "изобретений",
    "интеллектуальной собственности",
    "патентных",
    "часть четвертую Гражданского кодекса",
    "полезных моделей",
    "принудительной",
]
# Мигрантские патенты и региональные акты в ленту не попадают.
NOISE = re.compile(
    r"трудовой деятельности|иностранн\w+ граждан|лицом без гражданства|"
    r"(Правительства|Губернатора|Главы) (Республики|[А-ЯЁ]\w+ (области|края))|автономного округа",
    re.I,
)
# Предмет акта (текст в кавычках) должен касаться патентования, кадровые приказы ведомства не нужны.
RELEVANT_ACT = re.compile(
    r"изобретен|полезн\w* модел|промышленн\w* образц|патент|пошлин|экспертиз|заявк|лиценз|"
    r"Гражданского кодекса|интеллектуальн\w* прав|результат\w* интеллектуальной деятельности",
    re.I,
)
STAFF = re.compile(
    r"налог|должност|гражданск\w* служ|коррупц|конфликт\w* интерес|служебн|персональн\w* данн", re.I
)
RELEVANT_NEWS = re.compile(
    r"закон|приказ|постановлени|правил|регламент|пошлин|изменени|порядок|требовани|"
    r"лекарств|фарм|принудительн|экспертиз|патентн\w+ (охран|прав)",
    re.I,
)
NEWS_SOURCES = [
    ("ЕАПВ", "https://www.eapo.org/news/", ""),
]


def pravo_acts(fetcher=fetch) -> list[dict]:
    """Нормативные акты о патентах и изобретениях, новые сверху."""
    seen, out = set(), []
    for q in PRAVO_QUERIES:
        url = PRAVO_API + "?" + urllib.parse.urlencode({"PageSize": 30, "Index": 1, "Name": q})
        try:
            body = json.loads(fetcher(url).decode("utf-8"))
        except Exception:  # недоступный запрос не должен останавливать остальные
            continue
        for it in body.get("items") or []:
            eo = it.get("eoNumber")
            title = re.sub(r"\s+", " ", it.get("complexName") or it.get("name") or "").strip()
            subject = title.split('"', 1)[-1]
            if not eo or eo in seen or NOISE.search(title):
                continue
            if not RELEVANT_ACT.search(subject) or STAFF.search(subject):
                continue
            seen.add(eo)
            out.append(
                {
                    "id": f"pravo:{eo}",
                    "source": "Официальный портал правовой информации",
                    "title": title,
                    "date": (it.get("documentDate") or "")[:10],
                    "published": (it.get("publishDateShort") or "")[:10],
                    "url": PRAVO_DOC + eo,
                    "kind": "act",
                }
            )
    out.sort(key=lambda x: x["published"], reverse=True)
    return out


def news(fetcher=fetch) -> list[dict]:
    """Новости ФИПС и ЕАПВ о правилах, пошлинах, законах и лекарствах."""
    out = []
    for name, url, base in NEWS_SOURCES:
        try:
            page = fetcher(url).decode("utf-8", errors="replace")
        except Exception:
            continue
        seen = set()
        for href, text in re.findall(r'<a[^>]+href="([^"]*news[^"]+)"[^>]*>(.*?)</a>', page, re.S):
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(text))).strip()
            if len(title) < 25 or href in seen or not RELEVANT_NEWS.search(title):
                continue
            seen.add(href)
            link = href if href.startswith("http") else base + href
            out.append(
                {
                    "id": f"news:{link}",
                    "source": name,
                    "title": title,
                    "date": "",
                    "published": "",
                    "url": link,
                    "kind": "news",
                }
            )
    return out
