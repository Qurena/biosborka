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

# Причина остановки по whyStopped (R02). Храним дословную причину и её разбор: какие мотивы
# названы, какие прямо исключены («not related to safety»), насколько явно назван вред, к чему
# относится остановка (исследование, рукав, программа, другое исследование) и какие вещества
# названы в тексте. «Решение спонсора» само по себе мотива не раскрывает, промежуточный анализ
# без результата провала не означает, а остановка ничего не говорит о доступности прав.
STOP_CUES = [
    (
        "positive",
        r"endpoint (had been|has been|was) reached|activity signal (had been|has been|"
        r"was) observed|sufficient data (had been|has been|were|was) collected|"
        r"met (its|the) primary (end ?point|objective)",
    ),
    (
        "completed",
        r"enrol\w* (completion|complete[d]?\b|(to [\w ]{1,40} )?(has been|was) met)|"
        r"meeting (the )?study objectives|met (study|its|the) objectives|"
        r"end of (the )?initial phase|completed as planned",
    ),
    (
        "safety_explicit",
        r"no safe (and tolerable )?dos\w*|\baes?\b|"
        r"toxicit|adverse (event|reaction|effect)s?|dose[- ]limiting|\bdlts?\b|"
        r"\bdeaths?\b|\bdied\b|fatal|\bsaes?\b|safety (issue|event|signal|"
        r"finding|concern)s?|unfavou?rable benefit[- ]risk|malignanc|"
        r"urgent safety measure",
    ),
    (
        "efficacy",
        r"futil|lack of (efficacy|benefit|response|activity)|(did not|didn't|failed to|"
        r"does not|do not|could not) (meet|demonstrate|support|achieve|show|yield)|"
        r"not (achieved|met)\b|no significant improvement|ineffective|"
        r"insufficient (efficacy|activity)|\befficacy\b|suboptimal (treatment )?response|"
        r"inability to meet (the )?(protocol|study) objectives",
    ),
    ("safety_implied", r"clinical hold|safety data|benefit[- ]risk|benefit and risk|\bsafety\b"),
    (
        "business",
        r"business|strateg|portfolio|reprioriti|prioriti[sz]|funding|financ|budget|"
        r"commercial|acquisi|merger|resourc|development goals|program(me)? "
        r"considerations|company'?s assets|treatment landscape|could no longer be "
        r"supplied|licens|partner|not funded|withdr\w* (its |their )?support|"
        r"support (was )?withdrawn|(changes|change) in support|insufficient support|"
        r"pulled out|sponsor closed|loss of (research )?support|"
        r"did not receive (the )?(anticipated )?funding|\bgrant\b|standard of care",
    ),
    (
        "regulatory",
        r"\bind\b|\birb\b|ethic\w* committee|regulat\w* (authorit|agenc|requirement|decision)|"
        r"state council|prohibited|hgrac|amendment|accelerated approval|fda agreement|"
        r"\bohrp\b|policy change|\bfwa\b",
    ),
    (
        "supply",
        r"\bsupply\b|shortage|unavailab|no drug|drugs?/equipment|no longer available|"
        r"formulation|stability",
    ),
    (
        "enrollment",
        r"(slow|low|poor|insufficient|limited|lack of|inadequate) (timely )?"
        r"(enrol|accrual|recruit)|"
        r"\baccrual\b|(enrol|recruit)\w* (challenges|difficult\w*|issues|"
        r"was slow|rate)|disinterest|unable to (enrol|recruit)|"
        r"difficult\w* (in |with )?(recruit|enrol)|no (participants|patients|subjects)\b|"
        r"participation|slower than (anticipated|expected) (enrol|accrual|recruit)|"
        r"enrol\w* (has )?declined",
    ),
    (
        "interim",
        r"interim analys|\bdsm[bc]\b|data (and safety )?monitoring|\bsdmc\b|"
        r"review of events",
    ),
    (
        "organizational",
        r"\bpi\b|principal investigator|investigator (left|depart|request|decision)|"
        r"departure|new institution|site (clos|issue)|staff|covid|pandemic|timeline|logistic",
    ),
    ("temporary", r"temporar\w*|suspen\w*|\bhold\b|paus\w*"),
    (
        "sponsor_decision",
        r"sponsor'?s?\s*decision|company decision|sponsor (has )?decided|"
        r"decided to (discontinue|terminate|stop)|terminated by the sponsor|"
        r"decision of the sponsor",
    ),
    ("administrative", r"administrative"),
]
_NEGATION = re.compile(
    r"\bnot\b|\bno\b|\bnon[- ]|\bwithout\b|\bunrelated\b|"
    r"\bindependent(ly)?\b|n't\b|\bnor\b|\brather than\b"
)
_CLAUSES = re.compile(r"[.;!?]\s|\bbut\b|\bhowever\b|\bwhereas\b")
STOP_PRIMARY_ORDER = (
    "safety_explicit",
    "efficacy",
    "positive",
    "completed",
    "safety_implied",
    "enrollment",
    "regulatory",
    "business",
    "supply",
    "interim",
    "organizational",
    "temporary",
    "sponsor_decision",
    "administrative",
)
# Ключ для совместимости со старыми срезами и фильтрами (models.STOP_REASONS)
LEGACY_REASON = {
    "safety_explicit": "safety",
    "safety_implied": "safety_unclear",
    "efficacy": "efficacy",
    "positive": "positive",
    "business": "business",
    "enrollment": "enrollment",
    "interim": "interim",
    "sponsor_decision": "sponsor_decision",
    "administrative": "other",
    "completed": "completed",
    "regulatory": "regulatory",
    "supply": "supply",
    "organizational": "organizational",
    "temporary": "temporary",
}
STOP_LABELS_RU = {
    "safety": "вред или риск для пациентов назван прямо",
    "safety_unclear": "упомянута безопасность, вред прямо не назван",
    "efficacy": "недостаточная эффективность",
    "positive": "цель достигнута досрочно",
    "business": "деловое или стратегическое решение",
    "enrollment": "трудности с набором",
    "interim": "анализ или пересмотр данных без названного итога",
    "sponsor_decision": "решение спонсора без названного мотива",
    "completed": "набор или этап завершён по плану",
    "regulatory": "решение регулятора или этического комитета",
    "supply": "проблемы с препаратом или его поставкой",
    "organizational": "организационная причина у исследователя или площадки",
    "temporary": "временная приостановка",
    "other": "другая причина",
    "unknown": "причина не указана",
}


def interpret_stop(why: str | None, names: list[str] | None = None) -> dict:
    """Разбор whyStopped: мотивы, исключённые мотивы, уровень и названные вещества."""
    out = {
        "quote": why,
        "labels": [],
        "excluded": [],
        "primary": "unknown",
        "level": "trial",
        "named": [],
        "explicit_harm": False,
    }
    if not why or not why.strip():
        return out
    text = why.lower()
    # «другой препарат с лучшим профилем безопасности» — не причина остановки этого препарата
    text_cues = re.sub(r"better (safety|efficacy)[/ a-z]{0,30}profile", " ", text)
    # «завершат наблюдение за безопасностью по протоколу» — процедура, а не причина
    text_cues = re.sub(
        r"safety (follow[- ]?up|monitoring|assessments?|visits?|reporting)", " ", text_cues
    )
    found, excluded = set(), set()
    for clause in _CLAUSES.split(text_cues):
        for label, pattern in STOP_CUES:
            for m in re.finditer(pattern, clause):
                prefix = " ".join(clause[: m.start()].split()[-12:])
                prefix = re.sub(r"\bno longer\b|\bnot only\b", " ", prefix)
                if _NEGATION.search(prefix) or re.search(r"non[- ]$", clause[: m.start()]):
                    excluded.add(label)
                else:
                    found.add(label)
    # «review of safety and efficacy data» без итога — не вред и не провал
    if (
        re.search(r"review(ing)? (of )?(the )?(available )?safety( and efficacy)? data", text)
        and "safety_explicit" not in found
    ):
        found.discard("safety_implied")
        found.discard("efficacy")
        found.add("interim")
    if "positive" in found or "completed" in found:
        found.discard("efficacy")
    # «набор приостановлен из-за отзыва IND» — причина регуляторная, а не трудности набора
    if "regulatory" in found:
        found.discard("temporary")
    if found & {"safety_explicit"}:
        found.discard("safety_implied")
    if "safety_implied" in excluded or "safety_explicit" in excluded:
        excluded.update({"safety_implied", "safety_explicit"})
    labels = [x for x in STOP_PRIMARY_ORDER if x in found]
    out["labels"] = [LEGACY_REASON[x] for x in labels]
    out["excluded"] = sorted({LEGACY_REASON[x] for x in excluded if x not in found})
    out["primary"] = LEGACY_REASON[labels[0]] if labels else "other"
    out["explicit_harm"] = "safety_explicit" in found
    if re.search(
        r"related (clinical )?(trial|study)|another (clinical )?(trial|study)|"
        r"parent study|other (clinical )?(trial|study)",
        text,
    ):
        out["level"] = "related_trial"
    elif re.search(
        r"\b(arm|cohort|part)\b.{0,60}\b(terminat|stopp|clos|halt)|"
        r"(terminat|stopp|clos|halt).{0,60}\b(arm|cohort)\b",
        text,
    ):
        out["level"] = "arm"
    elif re.search(
        r"program|development (goals|plan)|all (remaining )?(studies|trials)|"
        r"company'?s assets",
        text,
    ):
        out["level"] = "program"
    for n in names or []:
        n_l = n.lower().strip()
        if len(n_l) >= 4 and re.search(r"(?<![a-z0-9])" + re.escape(n_l) + r"(?![a-z0-9])", text):
            out["named"].append(n)
    return out


def classify_stop(why: str | None) -> str:
    """Главный мотив остановки (ключ STOP_REASONS)."""
    return interpret_stop(why)["primary"]


def phase_label(phases: list[str] | None) -> str | None:
    if not phases:
        return None
    labels = [PHASE_LABELS.get(p, p) for p in phases]
    if len(labels) == 1:
        return labels[0]
    numbers = [lab.replace("Phase ", "") for lab in labels]
    return "Phase " + "/".join(numbers)  # «Phase 1/2», «Phase 2/3» — совмещённые фазы


def precision(d: str | None) -> str | None:
    """Точность исходной даты: day, month или year (CT.gov пишет «2026-11» без дня)."""
    if not d:
        return None
    return {10: "day", 7: "month", 4: "year"}.get(len(d), "day")


def published_on(e: Event) -> str:
    """Когда сведение стало публичным: дата публикации источника, иначе дата события."""
    return (e.source.published_at or e.event_date or "")[:10]


def known_on(e: Event, cutoff: date) -> bool:
    """Режим «что было публично известно на дату» (R07): событие, опубликованное позже
    даты отсечения, в срез не попадает, даже если само произошло раньше. Месяц без дня
    считается известным только после конца этого месяца."""
    d = published_on(e)
    if not d:
        return False
    if len(d) == 7:
        y, m = int(d[:4]), int(d[5:7])
        d = date(y + (m == 12), m % 12 + 1, 1).isoformat()
    return d <= cutoff.isoformat()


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
        "start_date_type": start_type,
        "primary_completion": pc_date,
        "primary_completion_type": pc_type,
        "has_results": bool(study.get("hasResults")),
        "intervention_other_names": other_names,
        "intervention_types": itypes,
        "arm_roles": arm_roles(arms),
        "arm_descriptions": [
            g.get("description") for g in arms.get("armGroups", []) or [] if g.get("description")
        ][:8],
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
            details={**details, "date_precision": precision(event_date)},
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
        names = sorted({n for i in interventions for n in [i, *other_names.get(i, [])]})
        stop = interpret_stop(why, names)
        ev = make("trial_stopped", last_update, last_update, stop_reason=stop["primary"])
        ev.details["why_stopped"] = why
        ev.details["stop"] = stop
        # CT.gov хранит только текущий статус: дата — обновление записи, остановка могла
        # произойти раньше (R07). Это видно в досье рядом с датой.
        ev.details["date_basis"] = "last_update"
        events.append(ev)
    return events


def arm_roles(arms: dict) -> dict[str, str]:
    """Роль вмешательства по группам CT.gov: исследуемое, контроль или фоновая терапия
    (есть и в исследуемой, и в контрольной группе). Без групп роль не определена."""
    kinds: dict[str, set[str]] = {}
    for g in arms.get("armGroups", []) or []:
        for n in g.get("interventionNames", []) or []:
            name = re.sub(r"^[A-Za-z ]+:\s*", "", n).strip()
            kinds.setdefault(name, set()).add(g.get("type") or "")
    out = {}
    for name, ks in kinds.items():
        exp = "EXPERIMENTAL" in ks
        ctrl = bool(ks & {"ACTIVE_COMPARATOR", "PLACEBO_COMPARATOR", "SHAM_COMPARATOR"})
        out[name] = (
            "background"
            if exp and ctrl
            else "investigational"
            if exp
            else "control"
            if ctrl
            else "undetermined"
        )
    return out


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
    published_iso = f"{published[:4]}-{published[4:6]}-{published[6:8]}" if published else iso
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
        if not row.get("evidence_quote") or not row.get("checked_by"):
            continue  # черновик: без дословной цитаты и проверившего фактом не считается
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
                    "decision_country": row.get("country"),
                    "authority": row.get("registry"),
                    "date_precision": precision(row.get("event_date")),
                },
            )
        )
    return events
