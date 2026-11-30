"""ClinicalTrials.gov API v2: интервенционные исследования I/II фазы (вкл. совмещённые)
с центрами в США, Японии или Китае, обновлённые в выбранный период.

Японию и Китай частично покрываем через CT.gov (центры в этих странах), т.к. парсинг
jRCT/JPRN запрещён правилами реестра (ответ экспертов кейса); национальные карточки
сверяются вручную (sources/manual.py).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from app.radar.sources.http import content_hash, get_json

API = "https://clinicaltrials.gov/api/v2/studies"
COUNTRIES = {"United States": "US", "Japan": "JP", "China": "CN"}
FIELDS = (
    ",".join(
        f"protocolSection.{m}"
        for m in (
            "identificationModule",
            "statusModule",
            "sponsorCollaboratorsModule",
            "conditionsModule",
            "designModule",
            "armsInterventionsModule",
            "descriptionModule.briefSummary",
            "contactsLocationsModule.locations.country",
        )
    )
    + ",hasResults"
)


def build_query(date_from: date, date_to: date, phases=("PHASE1", "PHASE2")) -> str:
    phase = " OR ".join(f"AREA[Phase]{p}" for p in phases)
    countries = " OR ".join(f'"{c}"' if " " in c else c for c in COUNTRIES)
    return (
        f"AREA[LastUpdatePostDate]RANGE[{date_from.isoformat()},{date_to.isoformat()}]"
        f" AND ({phase})"
        " AND AREA[StudyType]INTERVENTIONAL"
        " AND AREA[InterventionType](DRUG OR BIOLOGICAL OR GENETIC)"
        f" AND AREA[LocationCountry]({countries})"
    )


def fetch_studies(
    date_from: date,
    date_to: date,
    cache_dir: Path | None = None,
    page_size: int = 200,
    max_pages: int | None = None,
) -> Iterator[dict]:
    """Выдаёт сырые записи: {'record': study, 'fetched_at', 'query', 'content_hash'}."""
    query = build_query(date_from, date_to)
    token = None
    pages = 0
    while True:
        params = {
            "filter.advanced": query,
            "pageSize": page_size,
            "fields": FIELDS,
            "sort": "LastUpdatePostDate:desc",
            "countTotal": "true",
        }
        if token:
            params["pageToken"] = token
        body, fetched_at = get_json(f"{API}?{urlencode(params)}", cache_dir)
        for study in body.get("studies", []):
            yield {
                "record": study,
                "fetched_at": fetched_at,
                "query": query,
                "content_hash": content_hash(study),
                "total": body.get("totalCount"),
            }
        token = body.get("nextPageToken")
        pages += 1
        if not token or (max_pages is not None and pages >= max_pages):
            break


def study_url(nct_id: str) -> str:
    return f"https://clinicaltrials.gov/study/{nct_id}"


RESULT_FIELDS = (
    "protocolSection.identificationModule.nctId,protocolSection.outcomesModule,"
    "resultsSection.outcomeMeasuresModule"
)


def fetch_results(nct_id: str, cache_dir: Path | None = None) -> dict:
    """Первичная точка и её результаты по группам (раздел результатов CT.gov)."""
    params = {"fields": RESULT_FIELDS}
    body, fetched_at = get_json(f"{API}/{nct_id}?{urlencode(params)}", cache_dir)
    return {"record": body, "fetched_at": fetched_at}


def primary_outcome(record: dict) -> dict | None:
    """Первичная точка: название, срок, группы со знаменателями и значениями, анализ.
    Направление эффекта без анализа не выводим: это делает клиницист."""
    oms = ((record.get("resultsSection") or {}).get("outcomeMeasuresModule") or {}).get(
        "outcomeMeasures"
    ) or []
    prim = next((o for o in oms if o.get("type") == "PRIMARY"), None)
    if not prim:
        planned = ((record.get("protocolSection") or {}).get("outcomesModule") or {}).get(
            "primaryOutcomes"
        ) or []
        if not planned:
            return None
        return {
            "title": planned[0].get("measure"),
            "timepoint": planned[0].get("timeFrame"),
            "groups": [],
            "analyses": [],
            "status": "results_not_posted",
        }
    denoms = {
        c["groupId"]: c.get("value")
        for d in prim.get("denoms") or []
        for c in d.get("counts") or []
    }
    values = {}
    for cl in prim.get("classes") or []:
        for cat in cl.get("categories") or []:
            for m in cat.get("measurements") or []:
                values.setdefault(m["groupId"], m)
    groups = [
        {
            "id": g["id"],
            "title": g.get("title"),
            "n": denoms.get(g["id"]),
            "value": (values.get(g["id"]) or {}).get("value"),
            "spread": (values.get(g["id"]) or {}).get("spread"),
        }
        for g in prim.get("groups") or []
    ]
    analyses = [
        {
            "groups": a.get("groupIds"),
            "p": a.get("pValue"),
            "method": a.get("statisticalMethod"),
            "estimate": a.get("paramValue"),
            "ci": [a.get("ciLowerLimit"), a.get("ciUpperLimit")],
        }
        for a in prim.get("analyses") or []
    ]
    return {
        "title": prim.get("title"),
        "timepoint": prim.get("timeFrame"),
        "unit": prim.get("unitOfMeasure"),
        "param": prim.get("paramType"),
        "groups": groups,
        "analyses": analyses,
        "status": "posted" if groups else "posted_without_values",
    }


def fetch_by_ids(nct_ids: list[str], cache_dir: Path | None = None) -> Iterator[dict]:
    """Записи отслеживаемых исследований по NCT-номерам (список отслеживания команды)."""
    ids = sorted({i.strip().upper() for i in nct_ids if i and i.strip()})
    if not ids:
        return
    params = {"filter.ids": ",".join(ids), "pageSize": len(ids), "fields": FIELDS}
    body, fetched_at = get_json(f"{API}?{urlencode(params)}", cache_dir)
    for study in body.get("studies", []):
        yield {
            "record": study,
            "fetched_at": fetched_at,
            "query": f"ids:{','.join(ids)}",
            "content_hash": content_hash(study),
            "total": len(ids),
        }
