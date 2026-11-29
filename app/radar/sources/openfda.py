"""openFDA Drugs@FDA: одобрения новых препаратов (ORIG) и новых показаний (SUPPL EFFICACY).

openFDA ищет по заявке целиком, поэтому подходящие подачи отбираются повторно по дате.
Biologics, которые CDER не ведёт в Drugs@FDA (часть вакцин и клеточных продуктов CBER),
сюда не попадают — для них ручные события (Purple Book / CBER approvals).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.parse import quote

from app.radar.sources.http import content_hash, get_json

API = "https://api.fda.gov/drug/drugsfda.json"


def _d(value: date) -> str:
    return value.strftime("%Y%m%d")


def fetch_approvals(
    date_from: date, date_to: date, cache_dir: Path | None = None, limit: int = 100
) -> Iterator[dict]:
    search = (
        f"submissions.submission_status_date:[{_d(date_from)} TO {_d(date_to)}]"
        " AND submissions.submission_status:AP"
    )
    skip = 0
    while True:
        url = f"{API}?search={quote(search, safe=':[]')}&limit={limit}&skip={skip}"
        try:
            body, fetched_at = get_json(url, cache_dir)
        except Exception as exc:  # openFDA отвечает 404, если совпадений нет
            if "404" in str(exc):
                return
            raise
        results = body.get("results", [])
        for app in results:
            for sub in app.get("submissions", []):
                status_date = sub.get("submission_status_date", "")
                if sub.get("submission_status") != "AP":
                    continue
                if not (_d(date_from) <= status_date <= _d(date_to)):
                    continue
                number = app.get("application_number", "")
                if not number.startswith(("NDA", "BLA")):
                    continue  # ANDA = дженерик, не новая молекула
                kind = None
                cls = (sub.get("submission_class_code") or "").upper()
                if sub.get("submission_type") == "ORIG" and (
                    number.startswith("BLA") or cls.startswith("TYPE 1")
                ):
                    kind = "approval"  # NME (NDA Type 1) или новый биопрепарат (BLA)
                elif sub.get("submission_type") == "SUPPL" and cls == "EFFICACY":
                    kind = "new_indication"
                if kind is None:
                    continue
                yield {
                    "kind": kind,
                    "application": app,
                    "submission": sub,
                    "fetched_at": fetched_at,
                    "content_hash": content_hash(sub),
                }
        total = body.get("meta", {}).get("results", {}).get("total", 0)
        skip += limit
        if skip >= total or not results or skip >= 25000:
            break


def application_url(application_number: str) -> str:
    number = "".join(ch for ch in application_number if ch.isdigit())
    return (
        "https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm"
        f"?event=overview.process&ApplNo={number}"
    )
