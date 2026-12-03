"""Досье кандидата по пяти разделам кейса: когорта → препарат и схема → клинические
доказательства → годовая потребность РФ → продуктовая гипотеза.

Факты берутся только из событий среза (с URL и тремя датами) и из ручного контекста РФ,
закреплённого в срезе (у каждого значения — источник). Пробелы перечисляются явно: поле,
вид пропуска, кому задать вопрос и какой маршрут зависит от ответа.
"""

from __future__ import annotations

import re

from app.radar import case_reference, competitors, market, pharmacoecon, recalc
from app.radar.entities import PHASE_ORDER
from app.radar.events import STOP_LABELS_RU
from app.radar.models import EVENT_TYPES

ROLE_RU = {
    "investigational": "исследуемое",
    "control": "контроль",
    "background": "фоновая терапия",
    "combination": "в комбинации, роль не определена",
    "undetermined": "роль не определена",
}
# Виды пропуска (R09, W02): разные состояния, не одно «нет данных».
# кому адресован открытый вопрос из проверки по России
RF_GAP_ASK = {
    "demand": "бизнес",
    "price": "бизнес",
    "access": "бизнес",
    "registration": "регуляторный отдел",
    "patent": "юрист",
    "alternative": "клиницист",
    "cohort": "клиницист",
}

RF_FIELD_RU = {
    "cohort": "Когорта",
    "alternative": "Лечение в России",
    "registration": "Регистрация",
    "price": "Цена",
    "demand": "Число пациентов",
    "access": "Доступ и финансирование",
    "patent": "Патенты",
}

GAP_STATUS = {
    "not_checked": "не проверено",
    "not_found": "проверено, не найдено",
    "not_published": "не опубликовано",
    "not_extracted": "документ есть, поле не извлечено",
    "conflict": "противоречие источников",
    "not_applicable": "не применимо",
    "confirmed_zero": "подтверждённый ноль",
    "unavailable": "источник недоступен",
}


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").casefold())


def _role(e: dict, c: dict) -> str:
    """Роль вещества в исследовании по группам CT.gov; неизвестная роль остаётся явной."""
    names = {_norm(a) for a in [c["id"], c["name"], *c["aliases"]]}
    for interv, role in (e["details"].get("arm_roles") or {}).items():
        if _norm(interv) in names or any(_norm(p) in names for p in re.split(r"\s*\+\s*", interv)):
            return role
    for partners in (e["details"].get("co_administered") or {}).values():
        if any(_norm(p) in names for p in partners):
            return "combination"
    return "undetermined"


def _gap(field, status, why, ask=None, affects=None, question=None) -> dict:
    routes = ("разработка", "лицензирование", "производство", "наблюдать", "снизить приоритет")
    return {
        "field": field,
        "status": status,
        "status_label": GAP_STATUS[status],
        "why": why,
        "ask": ask,
        "affects": f"решение «{affects}»" if affects in routes else affects,
        "question": question,
    }


def _molecule_details(raw: dict | None, c: dict) -> dict | None:
    if not raw or not raw.get("publications"):
        return raw
    pubs = raw["publications"]
    names = []
    for name in (c["name"], *c["aliases"]):
        words = re.findall(r"[^\W_]+", name.casefold())
        if sum(map(len, words)) >= 4:
            names.append(r"[^\w]*".join(map(re.escape, words)))
    title_match = re.compile(r"(?<!\w)(?:" + "|".join(names) + r")(?!\w)") if names else None
    items = [
        p
        for p in pubs.get("items", [])
        if title_match and title_match.search((p.get("title") or "").casefold())
    ]
    return {**raw, "publications": {**pubs, "items": items, "count": len(items)}}


def _program_stage(trials: list[dict]) -> dict | None:
    phased = [t for t in trials if PHASE_ORDER.get(t["phase"], 0)]
    return max(
        phased,
        key=lambda t: (PHASE_ORDER[t["phase"]], t["published_at"] or ""),
        default=None,
    )


def _decision_reference(score: dict, readout: dict | None, team: dict | None) -> dict | None:
    reason = score["main_reason"]
    for item in score.get("constraints") or []:
        if item.get("url") and item["reason"] in reason:
            return {"url": item["url"], "label": item.get("source"), "date": item.get("date")}
    if readout and readout.get("url"):
        return {"url": readout["url"], "label": readout["source"], "date": readout.get("date")}
    if score.get("action_source") == "team":
        for step in (team or {}).get("steps", []):
            source = step.get("source") or ""
            doi = re.search(r"DOI (10\.\d+/[^\s]+[^\s.])", source)
            if doi and "Одногрупповые" in (step.get("decision") or ""):
                return {"url": f"https://doi.org/{doi.group(1)}", "label": source, "date": None}
    return None


def _patent_documents(ctx: dict, mol: dict | None) -> list[dict]:
    search = (mol or {}).get("rospatent") or {}
    papers = [dict(x) for x in ctx.get("patent_documents") or [] if x.get("id")]
    seen = {x["id"] for x in papers}
    papers += [
        {**hit, "fetched_at": search.get("fetched_at"), "basis": "Совпадение по названию"}
        for hit in search.get("hits", [])
        if hit.get("office") in ("RU", "EA") and hit.get("id") not in seen
    ]
    for number in re.findall(r"выданный EA (\d{6})", ctx.get("patents") or ""):
        reference = f"EA{number}B1"
        if any(hit.get("id") == reference for hit in papers):
            continue
        papers.append(
            {
                "id": reference,
                "office": "EA",
                "url": f"https://patents.google.com/patent/{reference}/ru",
                "basis": "Связь с кандидатом указана в закреплённой заметке команды",
            }
        )
    return papers


def _ru_check(ctx: dict) -> dict | None:
    """Проверка по России: записи с источниками, ГРЛС и вывод. None, если проверки не было."""
    evidence = ctx.get("rf_evidence") or []
    if not evidence and not ctx.get("rf_review") and not ctx.get("grls_summary"):
        return None
    grls = None
    if ctx.get("grls_checked"):
        grls = {
            "checked": ctx["grls_checked"],
            "registered": ctx.get("grls_registered"),
            "summary": ctx.get("grls_summary"),
            "url": ctx.get("grls_url"),
        }
    return {
        "verified_on": ctx.get("verified_on"),
        "review": ctx.get("rf_review"),
        "grls": grls,
        "evidence": evidence,
    }


def _technology(modality: str | None) -> dict:
    """Технологический маршрут по типу препарата из профиля компании (ответы эксперта)."""
    from app.radar.scoring import load_profile

    fit = load_profile()["technology_fit"]
    row = fit.get(modality or "unknown") or fit["other"]
    return {"entry": row["entry"], "route": row["route"], "modality": modality}


ENTRY_STATUS = {
    "быстрый вход": "ok",
    "нужны доп. инвестиции": "risk",
    "партнёр": "risk",
    "нужна оценка": "unknown",
}


def deal_readiness(
    c: dict, score: dict, evs: list[dict], mol: dict | None, tech: dict, ctx: dict | None = None
) -> dict:
    """Готовность к сделке: права, патенты, технология, данные, устойчивость разработчика.

    Статус пункта: ok (препятствий не видно), risk (нужна проверка или вложения),
    stop (закрывает маршрут), unknown (данных нет). Каждый пункт опирается на источник
    или прямо говорит, что данных нет.
    """
    from app.radar.events import interpret_stop

    mol = mol or {}
    ctx = ctx or {}
    items = []

    def add(key, label, status, text, url=None):
        items.append({"key": key, "label": label, "status": status, "text": text, "url": url})

    sponsors = c.get("sponsors") or []
    if sponsors:
        add(
            "holder",
            "Кто ведёт разработку",
            "ok",
            "Спонсор исследований в реестре: " + ", ".join(sponsors[:3]) + ".",
        )
    else:
        add("holder", "Кто ведёт разработку", "unknown", "Спонсор в реестрах не указан.")

    stops = [
        x
        for x in score.get("constraints") or []
        if x["kind"] == "stop" and x.get("route") == "лицензирование"
    ]
    rights = (score.get("axes") or {}).get("rights") or {}
    if stops:
        add("rights", "Права на Россию", "stop", stops[0]["reason"], stops[0].get("url"))
    elif (
        rights.get("value") is not None
        and rights.get("basis") == "fact"
        and rights["value"] >= 0.75
    ):
        add("rights", "Права на Россию", "ok", rights.get("why") or "Права подтверждены.")
    else:
        add(
            "rights",
            "Права на Россию",
            "unknown",
            "Свободна ли Россия в лицензии, знает только правообладатель. Нужен запрос.",
        )

    rp = mol.get("rospatent")
    docs = ctx.get("patent_documents") or []
    if docs and ctx.get("patents"):
        add(
            "patents",
            "Патенты в России и ЕАЭС",
            "risk",
            ctx["patents"],
            docs[0].get("url"),
        )
    elif rp is None:
        add(
            "patents",
            "Патенты в России и ЕАЭС",
            "unknown",
            "Поиск в базе Роспатента не проводился.",
        )
    elif rp.get("n_ru_ea"):
        add(
            "patents",
            "Патенты в России и ЕАЭС",
            "risk",
            f"Найдено документов: {rp['n_ru_ea']}. Юристу проверить сроки и притязания.",
        )
    else:
        add(
            "patents", "Патенты в России и ЕАЭС", "ok", "Поиск в базе Роспатента совпадений не дал."
        )

    add(
        "cmc",
        "Технология и производство",
        ENTRY_STATUS.get(tech.get("entry"), "unknown"),
        tech.get("route") or "Нужна оценка площадки.",
    )

    results = [e for e in evs if e["type"] == "results_posted"]
    if results:
        e = results[-1]
        add(
            "data",
            "Клинические данные",
            "ok",
            f"Результаты опубликованы в реестре, {e.get('event_date') or 'дата не указана'}.",
            e["source"]["url"],
        )
    else:
        add(
            "data",
            "Клинические данные",
            "risk",
            "Результатов в реестре пока нет. Решение зависит от следующей публикации.",
        )

    money = []
    for e in evs:
        if e["type"] != "trial_stopped":
            continue
        st = interpret_stop((e.get("details") or {}).get("why_stopped"))
        if st["primary"] in ("business", "sponsor_decision") or "business" in st["labels"]:
            money.append(e)
    if money:
        e = money[-1]
        quote = (e.get("details") or {}).get("why_stopped") or ""
        add(
            "finance",
            "Устойчивость разработчика",
            "risk",
            f"Исследование остановлено по деловой причине: «{quote}».",
            e["source"]["url"],
        )
    else:
        add(
            "finance",
            "Устойчивость разработчика",
            "ok",
            "Остановок по деловой причине в реестрах нет.",
        )

    price = (mol.get("ru") or {}).get("price")
    if ctx.get("grls_checked") and ctx.get("grls_summary"):
        add(
            "ru_reg",
            "Регистрация в России",
            "risk" if ctx.get("grls_registered") else "ok",
            ctx["grls_summary"],
            ctx.get("grls_url"),
        )
    elif price is None:
        add("ru_reg", "Регистрация в России", "unknown", "Реестр предельных цен не проверялся.")
    elif price.get("registered"):
        add(
            "ru_reg",
            "Регистрация в России",
            "risk",
            "Вещество уже зарегистрировано в России. Держатель регистрации есть в реестре цен.",
            price.get("url"),
        )
    else:
        add(
            "ru_reg",
            "Регистрация в России",
            "ok",
            "В реестре предельных цен вещества нет.",
            price.get("url"),
        )

    ready = sum(i["status"] == "ok" for i in items)
    verdict = (
        "stop"
        if any(i["status"] == "stop" for i in items)
        else "ok"
        if ready == len(items)
        else "risk"
    )
    return {"items": items, "ready": ready, "total": len(items), "verdict": verdict}


def build(snapshot: dict, candidate_id: str, rf_context: dict | None = None) -> dict:
    c = snapshot["candidates"][candidate_id]
    pinned = snapshot.get("rf_context")
    if pinned is not None:
        ctx = dict(pinned.get(candidate_id) or {})
        ctx_version = "закреплена в срезе"
    else:  # старые срезы: ручной контекст читается заново, это видно в досье и выгрузке
        resolved = case_reference.resolve_context(snapshot["candidates"], rf_context or {})
        ctx = resolved.get(candidate_id, {})
        ctx_version = "Исходная версия ручных данных не закреплена"
    evs = sorted(
        (snapshot["events"][i] for i in c["event_ids"]),
        key=lambda e: e.get("event_date") or "",
    )
    s = c["score"]
    mol = _molecule_details((snapshot.get("enrichment") or {}).get(candidate_id), c)
    gaps: list[dict] = []
    route = s["action"]

    def fact(text, ev, **extra):
        src = ev["source"]
        return {
            "text": text,
            "url": src["url"],
            "event_date": ev.get("event_date"),
            "published_at": src.get("published_at"),
            "fetched_at": src.get("fetched_at"),
            "source": src["name"],
            "record_id": src.get("record_id"),
            "event_type": ev["type"],
            "study_countries": ev["countries"] if ev["phase"] != "Registration" else [],
            "registration_jurisdictions": ev["countries"] if ev["phase"] == "Registration" else [],
            "kind": "registry",
            **extra,
        }

    rf_gap_fields = {g.get("field") for g in ctx.get("rf_gaps") or []}
    for g in ctx.get("rf_gaps") or []:
        gaps.append(
            _gap(
                f"rf_{g.get('field')}",
                "not_checked",
                g.get("text") or "",
                RF_GAP_ASK.get(g.get("field")),
                g.get("decision"),
            )
        )
    # 1. Когорта
    cohort = ctx.get("cohort")
    if not cohort:
        gaps.append(
            _gap(
                "cohort",
                "not_checked",
                "Российская группа пациентов не описана: стадия, линия лечения и численность.",
                "клиницист",
                route,
                "Какая группа пациентов в России подходит под показание кандидата "
                "и сколько их в год?",
            )
        )
    # 2. Препарат и схема
    trials_by_id: dict[str, dict] = {}
    partners = set()
    for e in evs:
        d = e["details"]
        for p in (d.get("co_administered") or {}).values():
            partners.update(p)
        src = e["source"]
        tid = d.get("nct_id")
        if src["name"] == "ctgov" and tid:
            existing = trials_by_id.get(tid)
            if existing and (existing["published_at"] or "") > (src.get("published_at") or ""):
                continue
            role = _role(e, c)
            trials_by_id[tid] = {
                "nct_id": tid,
                "title": e["title"],
                "phase": e["phase"],
                "status": d.get("overall_status"),
                "enrollment": d.get("enrollment"),
                "allocation": d.get("allocation"),
                "countries": e["countries"],
                "sponsor": e["sponsor"],
                "url": src["url"],
                "published_at": src.get("published_at"),
                "fetched_at": src.get("fetched_at"),
                "role": role,
                "role_label": ROLE_RU[role],
                "interventions": e["interventions"],
                "arms": d.get("arm_descriptions") or [],
                "controls": [
                    name
                    for name, arm_role in (d.get("arm_roles") or {}).items()
                    if arm_role == "control"
                ],
            }
    trials = list(trials_by_id.values())
    partners -= {c["name"], *c["aliases"]}
    comparator = ctx.get("comparator_rf")
    if not comparator:
        gaps.append(
            _gap(
                "comparator_rf",
                "not_checked",
                "Не указано, с каким лечением сравнивать препарат в России.",
                "клиницист",
                route,
                "Что реально назначают этой группе пациентов в России сейчас?",
            )
        )
    # 3. Доказательства
    evidence = []
    for e in evs:
        d = e["details"]
        text = f"{EVENT_TYPES.get(e['type'], e['type'])}: {e['title']}"
        extra = {"role_label": ROLE_RU[_role(e, c)]}
        if e["type"] == "trial_stopped":
            st = d.get("stop") or {}
            extra["stop"] = {
                "quote": d.get("why_stopped"),
                "interpretation": STOP_LABELS_RU.get(
                    st.get("primary") or e.get("stop_reason") or "unknown"
                ),
                "excluded": [STOP_LABELS_RU.get(x, x) for x in st.get("excluded", [])],
                "level": st.get("level"),
                "named": st.get("named", []),
            }
            extra["date_note"] = (
                "Дата — обновление записи в CT.gov. Остановка могла произойти раньше."
            )
        if e["type"] == "results_posted":
            extra["primary_outcome"] = d.get("primary_outcome")
        evidence.append(fact(text, e, **extra))
    readout = ctx.get("clinical_readout")
    signals = ctx.get("external_signals") or []
    for sgn in signals:
        evidence.append(
            {
                "text": sgn["summary"],
                "url": sgn.get("url"),
                "event_date": sgn.get("date"),
                "published_at": sgn.get("date"),
                "fetched_at": None,
                "source": sgn.get("source"),
                "kind": "external",
                "quote": sgn.get("quote"),
                "status": sgn.get("status"),
                "checked_by": sgn.get("checked_by"),
            }
        )
    has_results = any(e["type"] == "results_posted" for e in evs)
    if not has_results and not readout:
        gaps.append(
            _gap(
                "clinical_results",
                "not_published",
                "В реестре нет размещённых результатов. Нужны статьи или сообщения спонсора.",
                "клиницист",
                route,
            )
        )
    elif has_results and not readout:
        po = next(
            (e["details"].get("primary_outcome") for e in evs if e["type"] == "results_posted"),
            None,
        )
        if not po or po.get("status") != "posted" or not po.get("analyses"):
            gaps.append(
                _gap(
                    "primary_outcome",
                    "not_extracted",
                    "Результаты размещены, "
                    "направление эффекта по первичной точке мы не оценивали. Клинический "
                    "вывод отложен до чтения клиницистом.",
                    "клиницист",
                    route,
                    "Достигнута ли первичная точка и в какой группе пациентов?",
                )
            )
    conflict = None
    stops = [e for e in evs if e["type"] == "trial_stopped"]
    if stops and signals:
        conflict = {
            "registry": [
                {
                    "nct": e["details"].get("nct_id"),
                    "quote": e["details"].get("why_stopped"),
                    "url": e["source"]["url"],
                }
                for e in stops
            ],
            "external": [
                {
                    "source": x.get("source"),
                    "summary": x["summary"],
                    "url": x.get("url"),
                    "date": x.get("date"),
                }
                for x in signals
            ],
            "action": "Проверить клинический и регуляторный риск.",
        }
        gaps.append(
            _gap(
                "stop_reason",
                "conflict",
                "Реестр и сообщение компании описывают остановку по-разному.",
                "клиницист",
                "все маршруты",
                (signals[0].get("ask") or {}).get("question"),
            )
        )
    for sgn in signals:
        ask = sgn.get("ask")
        if ask and not conflict:
            gaps.append(
                _gap(
                    "external_signal",
                    "not_checked",
                    sgn["summary"],
                    ask.get("who"),
                    "все маршруты",
                    ask.get("question"),
                )
            )
    if readout and readout.get("ask"):
        gaps.append(
            _gap(
                "clinical_readout",
                "not_checked",
                readout["result"],
                readout["ask"].get("who"),
                route,
                readout["ask"].get("question"),
            )
        )
    titles = [e["title"] for e in evs]
    comparators = case_reference.comparators_for(c["conditions"], titles, cohort)
    team_key = ctx.get("team_dossier")
    team = case_reference.team_dossier(team_key) if team_key else None
    demand_block = None
    if ctx.get("demand"):
        allowed = pharmacoecon.DemandInputs.__dataclass_fields__
        inp = pharmacoecon.DemandInputs(**{k: v for k, v in ctx["demand"].items() if k in allowed})
        demand_block = pharmacoecon.demand(inp)
    # 4. Рынок РФ
    market_block = None
    if ctx.get("market"):
        params = market.from_dict(ctx["market"])
        market_block = {"params": params.to_dict(), "scenarios": market.scenarios(params)}
    elif not demand_block and not rf_gap_fields & {"demand", "price", "access"}:
        gaps.append(
            _gap(
                "rf_demand",
                "not_checked",
                "Для расчёта рынка России не хватает числа пациентов, доступа к лечению и цены.",
                "бизнес",
                route,
                "Какая цена и доля доступа реалистичны для этой группы?",
            )
        )
    if demand_block and demand_block["missing"]:
        gaps.append(
            _gap(
                "rf_demand_inputs",
                "not_checked",
                f"В расчёте спроса не заполнены вводы {', '.join(demand_block['missing'])}.",
                "клиницист",
                route,
            )
        )
    if demand_block and demand_block.get("missing_revenue"):
        gaps.append(
            _gap(
                "pack_price",
                "not_checked",
                "Для оборота в физических упаковках не "
                f"хватает вводов {', '.join(demand_block['missing_revenue'])}. Оборот "
                "показан в условных единицах.",
                "бизнес",
                route,
                "Какая форма выпуска, фасовка и цена упаковки?",
            )
        )
    if ctx.get("grls_checked") is None and "registration" not in rf_gap_fields:
        gaps.append(
            _gap(
                "grls",
                "unavailable",
                "Регистрацию в России (ГРЛС) мы не проверяли: реестр из нашей сети недоступен.",
                "бизнес",
                "производство",
                "Зарегистрирован ли препарат или его аналог в ГРЛС?",
            )
        )
    rp_checked = (mol or {}).get("rospatent")
    if ctx.get("patents") is None and rp_checked is None:
        gaps.append(
            _gap(
                "patents_ru",
                "not_checked",
                "Патенты в России и ЕАПВ мы ещё не проверили.",
                "юрист",
                "разработка, производство",
            )
        )
    elif rp_checked is not None and not rp_checked.get("n_ru_ea"):
        gaps.append(
            _gap(
                "patents_ru",
                "not_found",
                f"Поиск в базе Роспатента по названиям "
                f"{rp_checked.get('query')} совпадений не дал.",
                "юрист",
                "разработка, производство",
            )
        )
    gaps.append(
        _gap(
            "rights",
            "not_checked",
            "Доступность прав на Россию и условия сделки неизвестны до ответа правообладателя.",
            "бизнес",
            "лицензирование",
            "Свободны ли права на Россию и на каких условиях?",
        )
    )
    for k, ax in s["axes"].items():
        if ax["value"] is None and k not in ("rights",):
            gaps.append(_gap(f"axis_{k}", "not_checked", ax["why"], None, route))
    cons = s.get("constraints") or []
    deal = recalc.profile_for(ctx)
    revision = s["revision_trigger"]
    if readout and readout.get("primary_met") is False:
        revision = (
            "Пересмотреть после клинической проверки первичной точки "
            f"«{readout['primary_endpoint']}» "
            f"в {readout['trial']}: нужны статистическое сравнение по группам и объяснение состава "
            "анализируемой выборки."
        )
    decision = {
        "action": s["action"],
        "status": s.get("status"),
        "source": "Эксперт" if s.get("action_source") == "team" else "Автоматическая гипотеза",
        "reference": _decision_reference(s, readout, team),
        "decided_by": s.get("decided_by"),
        "decided_at": s.get("decided_at"),
        "auto_action": s.get("auto_action"),
        "auto_reason": s.get("auto_reason"),
        "next_action": s.get("next_action"),
        "route_limits": [x for x in cons if x["kind"] == "stop"],
        "checks": [x for x in cons if x["kind"] == "check"],
        "lifted": [x for x in cons if x["kind"] == "lifted"],
        "team_route_blocked": s.get("team_route_blocked"),
        "method_version": s.get("method_version"),
        "rf_review": ctx.get("rf_review"),
    }
    return {
        "candidate": {
            k: c[k]
            for k in (
                "id",
                "name",
                "aliases",
                "modality",
                "areas",
                "max_phase",
                "sponsors",
                "countries",
                "trial_ids",
                "conditions",
            )
        },
        "merge_evidence": c["merge_evidence"],
        "used_with": sorted(partners),
        "scale": s.get("scale"),
        "molecule": mol,
        "team_dossier": team,
        "watchlist": any(e["details"].get("watchlist") for e in evs),
        "rf_context": {
            k: v for k, v in ctx.items() if k not in ("market", "demand", "rf_evidence", "rf_gaps")
        },
        "rf_context_version": ctx_version,
        "decision": decision,
        "conflict": conflict,
        "deal_profile": {k: v for k, v in deal.items() if k != "params"} if deal else None,
        "technology": _technology(c.get("modality")),
        "competitors": competitors.activity(snapshot, candidate_id),
        "deal_readiness": deal_readiness(c, s, evs, mol, _technology(c.get("modality")), ctx),
        "ru_check": _ru_check(ctx),
        "sections": {
            "cohort": cohort,
            "drug_and_regimen": {
                "trials": trials,
                "program_stage": _program_stage(trials),
                "comparator_rf": comparator,
                "conditions": c["conditions"],
            },
            "clinical_evidence": evidence,
            "clinical_readout": readout,
            "rf_demand": market_block,
            "rf_demand_monthly": demand_block,
            "comparators": comparators,
            "patent_documents": _patent_documents(ctx, mol),
            "product_hypothesis": {
                "action": s["action"],
                "auto_action": s.get("auto_action"),
                "main_reason": s["main_reason"],
                "main_risk": s["main_risk"],
                "revision_trigger": revision,
                "next_action": s.get("next_action"),
                "status": s.get("status"),
                "score": s["score"],
                "coverage": s["coverage"],
                "priority": s["priority"],
                "axes": s["axes"],
                "stop_factors": s["stop_factors"],
                "constraints": cons,
                "rights_and_patents": ctx.get("patents"),
            },
        },
        "gaps": [g["why"] for g in gaps],
        "gap_items": gaps,
        "snapshot": {
            "id": snapshot.get("id"),
            "sha256": snapshot.get("_file_sha256"),
            "label": snapshot["label"],
            "period": snapshot["period"],
            "run_at": snapshot["run_at"],
            "method": snapshot.get("method"),
        },
    }


def to_markdown(d: dict) -> str:
    c, sec = d["candidate"], d["sections"]
    h = sec["product_hypothesis"]
    dec = d.get("decision") or {}
    snap = d["snapshot"]
    lines = [
        f"# Досье: {c['name']}",
        f"Алиасы: {', '.join(c['aliases'])}, модальность: {c['modality']}, "
        f"направления: {', '.join(c['areas'])}, макс. фаза: {c['max_phase']}",
        f"Срез: {snap.get('id') or snap['label']}, период {snap['period'].get('from')}…"
        f"{snap['period'].get('to')}, запуск {snap['run_at']}, метод "
        f"{(snap.get('method') or {}).get('version', 'не указан')}",
        f"SHA-256: {snap['sha256']}" if snap.get("sha256") else "",
        f"Ручные данные: {d.get('rf_context_version', 'не указано')}",
        "",
        f"## Решение: **{h['action']}** ({dec.get('source', 'Автоматическая гипотеза')}"
        f"{', ' + dec['status'] if dec.get('status') else ''})",
        f"- Главное основание: {h['main_reason']}",
        f"- Следующее действие: {h.get('next_action') or '—'}",
        f"- Основной риск: {h['main_risk']}",
        f"- Условие пересмотра: {h['revision_trigger']}",
    ]
    ref = dec.get("reference")
    if ref:
        lines.append(f"- Источник основания: [{ref['label'] or 'документ'}]({ref['url']})")
    if dec.get("decided_by"):
        lines.append(f"- Автор решения: {dec['decided_by']}, {dec.get('decided_at') or 'без даты'}")
    if dec.get("auto_action") and dec["source"] == "Эксперт":
        lines.append(
            f"- История решения: автоматическая гипотеза «{dec['auto_action']}», "
            f"решение команды «{h['action']}» ({dec.get('decided_by') or 'команда'}, "
            f"{dec.get('decided_at') or 'дата не указана'})"
        )
    elif dec.get("auto_action"):
        lines.append(f"- Исходная автоматическая гипотеза: «{dec['auto_action']}»")
    if dec.get("route_limits"):
        lines.append(
            "- Ограничения маршрутов: "
            + "; ".join(f"{x['route']}: {x['reason']}" for x in dec["route_limits"])
        )
    if dec.get("checks"):
        lines.append("- Требует проверки: " + "; ".join(x["reason"] for x in dec["checks"]))
    lines += [
        f"- Приоритет разбора {h['priority']} (балл {h['score']}, покрытие осей "
        f"{h['coverage']}). Это очередь разбора, не вероятность успеха."
    ]
    if d.get("conflict"):
        cf = d["conflict"]
        lines += ["", "## Противоречие источников"]
        lines += [f"- Реестр {r['nct']}: «{r['quote']}» ({r['url']})" for r in cf["registry"]]
        lines += [
            f"- {x['source']} ({x['date']}): {x['summary']} ({x['url']})" for x in cf["external"]
        ]
        lines.append(f"- Действие: {cf['action']}")
    lines += [
        "",
        "### Оценка по осям",
        "| Ось | Значение | Основание | Почему |",
        "|---|---|---|---|",
    ]
    for k, ax in h["axes"].items():
        lines.append(
            f"| {k} | {ax['value'] if ax['value'] is not None else 'нет данных'} | "
            f"{ax['basis']} | {ax['why']} |"
        )
    lines += [
        "",
        "## 1. Когорта пациентов",
        str(sec["cohort"] or "Пробел: не описана"),
        "",
        "## 2. Препарат и схема лечения",
    ]
    program = sec["drug_and_regimen"].get("program_stage")
    if program:
        lines.append(
            f"- Стадия конкретного протокола: {program['phase']}, "
            f"[CT.gov {program['nct_id']}]({program['url']}), "
            f"запись от {program['published_at'] or 'дата не указана'}"
        )
    for t in sec["drug_and_regimen"]["trials"]:
        lines.append(
            f"- [{t['nct_id']}]({t['url']}) {t['phase']}, {t['status']}, "
            f"n={t['enrollment']}, {t['allocation']}, {', '.join(t['countries'])}, "
            f"роль: {t['role_label']}, {t['title']}"
        )
    if d.get("used_with"):
        lines.append(f"- Применяется вместе с: {', '.join(d['used_with'])}")
    lines += [
        f"- Компаратор в РФ: {sec['drug_and_regimen']['comparator_rf'] or 'не указан'}",
        "",
        "## 3. Клинические доказательства (дата события / публикации / загрузки)",
    ]
    for f in sec["clinical_evidence"]:
        line = (
            f"- {f['text']} [{f['source']}]({f['url']}), {f.get('event_date')} / "
            f"{f.get('published_at')} / {f.get('fetched_at')}"
        )
        if f.get("registration_jurisdictions"):
            line += ", юрисдикция решения: " + ", ".join(f["registration_jurisdictions"])
        if f.get("study_countries"):
            line += ", страны исследования: " + ", ".join(f["study_countries"])
        if f.get("stop"):
            st = f["stop"]
            line += f", причина дословно: «{st['quote']}», разбор: {st['interpretation']}" + (
                f", прямо исключено: {', '.join(st['excluded'])}" if st["excluded"] else ""
            )
        if f.get("kind") == "external":
            line += f", цитата: «{f.get('quote')}», статус: {f.get('status')}"
        lines.append(line)
    ro = sec.get("clinical_readout")
    if ro:
        lines += [
            "",
            f"### Первичная точка {ro['trial']}: {ro['primary_endpoint']} ({ro['timepoint']})",
        ]
        lines += [f"- {g['name']}: n={g['n']}, {g['value']}" for g in ro["groups"]]
        lines.append(f"- Включено {ro['enrolled']}, в анализе {ro['analysed']}. {ro['result']}")
        lines.append(f"- Источник: {ro['source']} ({ro['url']}), статус: {ro['status']}")
    lines += ["", "## 4. Годовая потребность и выручка в РФ"]
    if sec["rf_demand"]:
        for name, scn in sec["rf_demand"]["scenarios"].items():
            y = scn["years"]
            lines.append(
                f"- {name}: запуск {scn['launch_year']}, год 1 — {y[0]['packs']} уп / "
                f"{y[0]['revenue_rub']:,} ₽; пик — {max(r['revenue_rub'] for r in y):,} ₽".replace(
                    ",", " "
                )
            )
    if sec.get("rf_demand_monthly"):
        dm = sec["rf_demand_monthly"]
        for y in dm["years"]:
            lines.append(
                f"- Помесячная модель, {y['year']}: стартов {_num(y['new'])}, "
                f"пациенто-месяцев {_num(y['patient_months'])}, "
                f"упаковок {_num(y['packs'])}, оборот в упаковках "
                f"{_num(y['revenue_rub'])} ₽"
            )
        for cv in dm.get("conventional") or []:
            lines.append(
                f"- Условный режим (1 ед. = пациенто-месяц), {cv['year']}: "
                f"{_num(cv['units'])} ед. → {_num(cv['revenue_rub'])} ₽"
            )
    if not sec["rf_demand"] and not sec.get("rf_demand_monthly"):
        lines.append("Расчёт не выполнен: нет вводов кандидата (см. пробелы).")
    dp = d.get("deal_profile")
    if dp:
        lines.append(f"- Сценарий сделки: {dp.get('label') or dp.get('asset')}")
    sc = d.get("scale")
    if sc:
        lines += [
            "",
            f"## Очередь экспертизы (шкала 0–100): {sc['s_min']}–{sc['s_max']}, "
            f"заполнено {sc['coverage_pct']}%, сужено "
            f"{sc.get('informative_pct', '—')}% → **{sc['action']}** "
            f"({sc['admission']}). Это не вероятность успеха.",
        ]
    comp = sec.get("comparators")
    if comp:
        lines += ["", "## С кем сравниваем"]
        lines.append(
            f"- Состояние: {', '.join(comp.get('state_labels') or []) or 'не определено'}"
            f"; линия: {comp.get('line_label') or 'не определена'}; биомаркеры: "
            f"{', '.join(comp.get('biomarkers') or []) or 'нет'}"
        )
        if comp.get("ask"):
            lines.append(f"- {comp['ask']}")
        for grp, title in (
            ("comparable", "Клинически сопоставимы"),
            ("indirect", "Косвенное сравнение"),
        ):
            rows = comp.get(grp) or []
            if rows:
                lines.append(f"- {title}:")
                lines += [
                    f"  - {t['name']} ({t['phase']}, {t['disease_state']}, n={t['n']}): "
                    f"{t['experimental']} против {t['control']}. Основание: {t['why']}"
                    + (f". Ограничения: {t['limits']}" if t.get("limits") else "")
                    for t in rows
                ]
        lines.append(f"- Стандарт в России: {comp.get('rf_standard')}")
    team = d.get("team_dossier")
    if team:
        lines += ["", f"## Разбор аналитиков: {team['title']}", team.get("subtitle", "")]
        for st in team.get("steps", []):
            lines.append(f"- **{st['step']}** {st['established']} _(источник: {st['source']})_")
        for r in team.get("rows", []):
            lines.append(f"- **{r['question']}** {r['data']} → {r['implication']}")
    mol = d.get("molecule")
    if mol:
        lines += ["", "## Что мы узнали о молекуле (ChEMBL, Europe PMC, FDA Orange Book)"]
        ch = mol.get("chembl")
        if ch:
            ch_date = next(
                (
                    src.get("fetched_at")
                    for src in mol.get("sources", [])
                    if src["name"] == "ChEMBL"
                ),
                None,
            )
            lines.append(
                f"- Запись о молекуле в [ChEMBL]({ch.get('url')}): тип {ch.get('type')}, "
                f"стадия {ch.get('max_phase')}, первое одобрение "
                f"{ch.get('first_approval') or 'не указано'}, загрузка {ch_date or 'не указана'}"
            )
        for mech in mol.get("mechanisms", [])[:1]:
            lines.append(f"- Механизм: {mech.get('moa')}")
        mc = mol.get("competitors")
        if mc:
            names = ", ".join(x["name"].lower() for x in mc["top"][:6])
            lines.append(
                f"- С тем же механизмом: {mc['n_late']} препаратов поздних стадий, "
                f"одобрено {mc['n_approved']} ({names})"
            )
        pubs = mol.get("publications") or {}
        if pubs.get("count"):
            lines.append(
                f"- Публикаций с названием кандидата в заголовке: {pubs['count']} "
                f"({pubs.get('search_url')})"
            )
            lines += [f"  - [{p['title']}]({p['url']}) {p.get('date')}" for p in pubs["items"]]
        rp = mol.get("rospatent")
        if rp:
            lines.append(
                f"- Роспатент (РФ и ЕАПВ): документов {rp['n_ru_ea']}, "
                f"выданных патентов {rp['n_granted']}"
            )
            lines += [
                f"  - [{x['title']}]({x['url']}) {x['office']} {x['kind']} {x['published']}"
                for x in rp["hits"][:5]
                if x["office"] in ("RU", "EA")
            ]
        ob = mol.get("orange_book")
        if ob:
            lines.append(f"- Патенты США действуют до {ob['last_expiry']}, всего {ob['n_patents']}")
    ctx = d.get("rf_context") or {}
    lines += [
        "",
        "## Права и путь реализации",
        "- Территория оценки: Россия. Доступность прав требует подтверждения правообладателя.",
        f"- Патенты и технология: {h['rights_and_patents'] or 'требуют проверки'}",
    ]
    if ctx.get("patents_source"):
        lines.append(f"- Основание: {ctx['patents_source']}")
    ru = d.get("ru_check")
    if ru and ru.get("evidence"):
        lines += ["", "## Проверка по России", ""]
        if ru.get("review"):
            lines.append(f"- Вывод: {ru['review'].get('text')} ({ru['review'].get('url')})")
        if ru.get("grls"):
            lines.append(f"- ГРЛС: {ru['grls'].get('summary')} ({ru['grls'].get('url')})")
        for x in ru["evidence"]:
            lines.append(
                f"- {RF_FIELD_RU.get(x.get('field'), x.get('field'))}: {x.get('text')} "
                f"[{x.get('id') or 'источник'}]({x.get('url')}), {x.get('locator') or ''}, "
                f"документ {x.get('date') or 'без даты'}, "
                f"проверено {x.get('checked_at') or 'без даты'}"
            )
    for p in sec.get("patent_documents", []):
        lines.append(f"- [{p.get('title') or p['id']}]({p['url']}): {p['basis']}")
    if dp and dp.get("rights_note"):
        lines.append(f"- Условия сделки: {dp['rights_note']}")
    lines += [
        "",
        "## 5. Что нужно уточнить",
        "| Поле | Вид пропуска | Почему | Кому | От ответа зависит | Вопрос |",
        "|---|---|---|---|---|---|",
    ]
    for g in d.get("gap_items") or []:
        lines.append(
            f"| {g['field']} | {g['status_label']} | {g['why']} | {g['ask'] or '—'} | "
            f"{g['affects'] or '—'} | {g['question'] or '—'} |"
        )
    if d["merge_evidence"]:
        lines += ["", "## Почему записи объединены в одного кандидата"]
        lines += [f"- {m['a']} ↔ {m['b']}: {m['why']}" for m in d["merge_evidence"]]
    return "\n".join(lines) + "\n"


def _num(v) -> str:
    if v is None:
        return "н/д"
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".").replace(",", " ")
    return str(v)
