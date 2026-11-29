"""Детерминированное извлечение событий из структурированных полей реестров (без LLM).

Каждое событие хранит три даты раздельно (требование кейса):
  event_date   — когда событие произошло (старт набора, остановка, одобрение…);
  published_at — когда источник его опубликовал/обновил запись;
  fetched_at   — когда мы загрузили запись.
"""

from __future__ import annotations

import re
from datetime import date

from app.radar.models import Event, Source
from app.radar.sources.ctgov import COUNTRIES, study_url
from app.radar.sources.openfda import application_url

PHASE_LABELS = {
    "EARLY_PHASE1": "Phase 1 (early)",
    "PHASE1": "Phase 1",
    "PHASE2": "Phase 2",
    "PHASE3": "Phase 3",
    "PHASE4": "Phase 4",
}
INTERVENTION_TYPES = {"DRUG", "BIOLOGICAL", "GENETIC"}

# Классификация причин остановки по whyStopped. Порядок важен: безопасность проверяется первой.
_STOP_RULES = [
    ("safety", r"safety|toxicit|adverse|death|died|fatal|\bsae\b|clinical hold|risk.benefit"),
    ("efficacy", r"futil|efficacy|lack of (benefit|response)|endpoint|interim analys|ineffective"),
    (
        "business",
        r"business|strateg|sponsor.{0,20}decision|company decision|portfolio|priorit|fund|"
        r"financ|budget|commercial|acquisi|merger|resource|license|partner",
    ),
    ("enrollment", r"enrol|accrual|recruit|slow"),
]


def phase_label(phases: list[str] | None) -> str | None:
    if not phases:
        return None
    labels = [PHASE_LABELS.get(p, p) for p in phases]
    if len(labels) == 1:
        return labels[0]
    numbers = [lab.replace("Phase ", "") for lab in labels]
    return "Phase " + "/".join(numbers)  # «Phase 1/2», «Phase 2/3» — совмещённые фазы


def classify_stop(why: str | None) -> str:
    if not why or not why.strip():
        return "unknown"
    text = why.lower()
    # Отрицания («not related to safety», «no safety concerns») не делают причину safety.
    text = re.sub(
        r"(not|un)\s*(related|due|attributable|associated)\s+(to|with)\s+(any\s+)?"
        r"(safety|efficacy)[\w\s]{0,20}|no\s+(new\s+)?(safety|efficacy)\s+"
        r"(concerns?|issues?|signals?|findings?)|without\s+(any\s+)?safety\s+\w+",
        " ",
        text,
    )
    for reason, pattern in _STOP_RULES:
        if re.search(pattern, text):
            return reason
    return "other"


def _in(d: str | None, start: date, end: date) -> bool:
    if not d:
        return False
    # Даты CT.gov бывают «YYYY-MM»: относим к первому числу месяца.
    value = d if len(d) == 10 else f"{d}-01"
    return start.isoformat() <= value <= end.isoformat()


def _dt(struct: dict | None) -> tuple[str | None, str | None]:
    struct = struct or {}
    return struct.get("date"), struct.get("type")


def ctgov_events(raw: dict, start: date, end: date) -> list[Event]:
    study = raw["record"]
    p = study.get("protocolSection", {})
    ident, status = p.get("identificationModule", {}), p.get("statusModule", {})
    design, arms = p.get("designModule", {}), p.get("armsInterventionsModule", {})
    sponsor = p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
    nct = ident.get("nctId")
    interventions = []
    other_names: dict[str, list[str]] = {}
    itypes: dict[str, str] = {}
    for item in arms.get("interventions", []) or []:
        if item.get("type") in INTERVENTION_TYPES and item.get("name"):
            interventions.append(item["name"])
            other_names[item["name"]] = item.get("otherNames", []) or []
            itypes[item["name"]] = item["type"]
    if not nct or not interventions:
        return []
    countries = sorted(
        {
            COUNTRIES[loc["country"]]
            for loc in p.get("contactsLocationsModule", {}).get("locations", []) or []
            if loc.get("country") in COUNTRIES
        }
    )
    last_update, _ = _dt(status.get("lastUpdatePostDateStruct"))
    first_post, _ = _dt(status.get("studyFirstPostDateStruct"))
    start_date, start_type = _dt(status.get("startDateStruct"))
    pc_date, pc_type = _dt(status.get("primaryCompletionDateStruct"))
    results_post, _ = _dt(status.get("resultsFirstPostDateStruct"))
    base = dict(
        title=ident.get("briefTitle") or ident.get("officialTitle") or nct,
        phase=phase_label(design.get("phases")),
        countries=countries,
        interventions=interventions,
        conditions=p.get("conditionsModule", {}).get("conditions", []) or [],
        sponsor=sponsor.get("name"),
        sponsor_class=sponsor.get("class"),
    )
    details = {
        "nct_id": nct,
        "org_study_id": ident.get("orgStudyIdInfo", {}).get("id"),
        "secondary_ids": [s.get("id") for s in ident.get("secondaryIdInfos", []) or []],
        "overall_status": status.get("overallStatus"),
        "enrollment": design.get("enrollmentInfo", {}).get("count"),
        "enrollment_type": design.get("enrollmentInfo", {}).get("type"),
        "allocation": design.get("designInfo", {}).get("allocation"),
        "masking": design.get("designInfo", {}).get("maskingInfo", {}).get("masking"),
        "start_date": start_date,
        "primary_completion": pc_date,
        "primary_completion_type": pc_type,
        "has_results": bool(study.get("hasResults")),
        "intervention_other_names": other_names,
        "intervention_types": itypes,
        "brief_summary": (p.get("descriptionModule", {}).get("briefSummary") or "")[:1500],
    }

    def make(kind: str, event_date: str | None, published: str | None, **extra) -> Event:
        return Event(
            id=f"ctgov:{nct}:{kind}",
            type=kind,
            event_date=event_date,
            source=Source(
                name="ctgov",
                url=study_url(nct),
                record_id=nct,
                published_at=published,
                fetched_at=raw["fetched_at"],
                content_hash=raw.get("content_hash"),
            ),
            details=dict(details),
            **base,
            **extra,
        )

    events = []
    if _in(first_post, start, end):
        events.append(make("trial_registered", status.get("studyFirstSubmitDate"), first_post))
    if start_type == "ACTUAL" and _in(start_date, start, end):
        events.append(make("enrollment_started", start_date, last_update))
    if _in(results_post, start, end):
        events.append(make("results_posted", results_post, results_post))
    if pc_type == "ACTUAL" and _in(pc_date, start, end):
        events.append(make("primary_completion", pc_date, last_update))
    overall = status.get("overallStatus")
    if overall in {"TERMINATED", "SUSPENDED", "WITHDRAWN"} and _in(last_update, start, end):
        why = status.get("whyStopped")
        ev = make("trial_stopped", last_update, last_update, stop_reason=classify_stop(why))
        ev.details["why_stopped"] = why
        events.append(ev)
    return events


def openfda_events(raw: dict) -> list[Event]:
    app, sub = raw["application"], raw["submission"]
    number = app.get("application_number", "")
    products = app.get("products", []) or []
    ingredients = sorted(
        {
            ing.get("name", "").strip()
            for prod in products
            for ing in prod.get("active_ingredients", []) or []
            if ing.get("name")
        }
    )
    brands = sorted({prod.get("brand_name") for prod in products if prod.get("brand_name")})
    openfda = app.get("openfda", {}) or {}
    status_date = sub.get("submission_status_date", "")
    iso = f"{status_date[:4]}-{status_date[4:6]}-{status_date[6:8]}" if status_date else None
    docs = sub.get("application_docs", []) or []
    published = min((d.get("date") for d in docs if d.get("date")), default=None)
    published_iso = (
        f"{published[:4]}-{published[4:6]}-{published[6:8]}" if published else iso
    )
    names = ingredients or openfda.get("generic_name", []) or brands
    title = f"FDA {raw['kind'].replace('_', ' ')}: {', '.join(brands or names)} ({number})"
    return [
        Event(
            id=f"openfda:{number}:{sub.get('submission_type')}{sub.get('submission_number')}",
            type=raw["kind"],
            event_date=iso,
            title=title,
            phase="Registration",
            countries=["US"],
            interventions=list(names),
            conditions=[],
            sponsor=app.get("sponsor_name"),
            sponsor_class="INDUSTRY",
            source=Source(
                name="openfda",
                url=application_url(number),
                record_id=number,
                published_at=published_iso,
                fetched_at=raw["fetched_at"],
                content_hash=raw.get("content_hash"),
            ),
            details={
                "application_number": number,
                "submission_class": sub.get("submission_class_code"),
                "submission_class_description": sub.get("submission_class_code_description"),
                "review_priority": sub.get("review_priority"),
                "brands": brands,
                # Торговое название — алиас единственного действующего вещества.
                "intervention_other_names": {names[0]: brands} if len(names) == 1 else {},
                "intervention_types": {
                    n: "BIOLOGICAL" if number.startswith("BLA") else "DRUG" for n in names
                },
                "pharm_class": openfda.get("pharm_class_epc", []),
                "letter_urls": [d.get("url") for d in docs if d.get("type") == "Letter"],
            },
        )
    ]


def manual_events(rows: list[dict], start: date, end: date, fetched_at: str) -> list[Event]:
    events = []
    for row in rows:
        if not _in(row.get("event_date") or row.get("published_at"), start, end):
            continue
        events.append(
            Event(
                id=f"manual:{row['id']}",
                type=row["type"],
                event_date=row.get("event_date"),
                title=row["title"],
                phase=row.get("phase"),
                countries=[row["country"]] if row.get("country") else [],
                interventions=row["interventions"],
                conditions=row.get("conditions", []),
                sponsor=row.get("sponsor"),
                sponsor_class=row.get("sponsor_class"),
                stop_reason=row.get("stop_reason"),
                source=Source(
                    name=f"manual:{row.get('registry', 'other')}",
                    url=row["url"],
                    record_id=row["id"],
                    published_at=row.get("published_at"),
                    fetched_at=row.get("fetched_at", fetched_at),
                    secondary=bool(row.get("secondary", False)),
                ),
                details={
                    "evidence_quote": row.get("evidence_quote"),
                    "checked_by": row.get("checked_by"),
                },
            )
        )
    return events
