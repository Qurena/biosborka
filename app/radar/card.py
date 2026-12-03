"""Карточка препарата в формате «Изварино Фармы» (пример: ралинепаг).

Семнадцать пунктов в четырёх блоках: механизм и конкуренты, производство в России, воронка
пациентов, цена и продажи, итоговое заключение. Карточка собирается из досье кандидата и
сценария спроса, если он есть. У каждого пункта отмечено основание: факт из источника,
допущение сценария или отсутствие данных. Неизвестное не заполняется догадкой.
"""

from __future__ import annotations

from app.radar import pharmacoecon
from app.radar.sources.rospatent import translit_inn

FACT, ASSUMPTION, MISSING = "факт", "допущение", "нет данных"
ROUTE_RU = {
    "разработка": "своя разработка",
    "лицензирование": "лицензия",
    "производство": "производство",
    "наблюдать": "ждать данных",
    "снизить приоритет": "отложить",
}
MODALITY_RU = {
    "small_molecule": "малая молекула",
    "antibody": "антитело",
    "peptide": "пептид",
    "cell_gene": "клеточная или генная терапия",
    "biologic_other": "биопрепарат",
    "other": "другой тип",
    "unknown": "тип не установлен",
}


def _row(n: str, label: str, value, basis: str, source: str = "") -> dict:
    if value in (None, "", []):
        return {"n": n, "label": label, "value": "нет данных", "basis": MISSING, "source": source}
    return {"n": n, "label": label, "value": value, "basis": basis, "source": source}


def _rub(v: float | None) -> str | None:
    return None if v is None else f"{v:,.0f}".replace(",", " ") + " ₽"


def _peak(result: dict) -> dict:
    """Пик по годам модели: старты, упаковки (физические или условные) и выручка."""
    years = result.get("years") or []
    conv = {c["year"]: c for c in result.get("conventional") or []}
    best = {"starts": 0.0, "packs": None, "revenue": None, "physical": False}
    for y in years:
        physical = y.get("packs") is not None
        packs = y["packs"] if physical else y.get("patient_months")
        revenue = (
            y.get("revenue_rub")
            if y.get("revenue_rub") is not None
            else conv.get(y["year"], {}).get("revenue_rub")
        )
        if packs is not None and (best["packs"] is None or packs > best["packs"]):
            best.update(packs=packs, revenue=revenue, physical=physical)
        best["starts"] = max(best["starts"], y.get("new") or 0.0)
    return best


def _scenario_runs(doc: dict, scenario_data: dict | None) -> dict:
    """Расчёт спроса по сценариям: низкий, базовый, высокий (или только базовый)."""
    runs = {}
    if scenario_data:
        from app.radar import rf_scenarios

        allowed = pharmacoecon.DemandInputs.__dataclass_fields__
        for name, params in rf_scenarios.demand_profiles(scenario_data).items():
            inp = pharmacoecon.DemandInputs(**{k: v for k, v in params.items() if k in allowed})
            runs[name] = {"inputs": params, "result": pharmacoecon.demand(inp)}
    elif doc["sections"].get("rf_demand_monthly"):
        dm = doc["sections"]["rf_demand_monthly"]
        runs["base"] = {"inputs": dm["inputs"], "result": dm}
    return runs


def _ru_evidence(doc: dict, *fields: str) -> tuple[str | None, str]:
    """Проверенные записи по России для пунктов карточки: текст и номера источников."""
    found = (doc.get("ru_check") or {}).get("evidence") or []
    xs = [x for x in found if x.get("field") in fields]
    if not xs:
        return None, ""
    xs = xs[:3]
    return " ".join(x["text"] for x in xs), ", ".join(x.get("id") or "источник" for x in xs)


def build(doc: dict, scenario_data: dict | None = None) -> dict:
    c, sec, mol = doc["candidate"], doc["sections"], doc.get("molecule") or {}
    hyp, tech = sec["product_hypothesis"], doc.get("technology") or {}
    ru = mol.get("ru") or {}
    runs = _scenario_runs(doc, scenario_data)
    base = runs.get("base")
    src_model = "сценарий спроса в досье" if base else ""
    if scenario_data:
        src_model = scenario_data["model"]["label"]

    # заголовок
    ru_name = next((translit_inn(n) for n in [c["name"], *c["aliases"]] if translit_inn(n)), None)
    title = f"{ru_name.capitalize()} ({c['name']})" if ru_name else c["name"]
    gl = ru.get("guidelines") or []
    nosology = (c.get("conditions") or [None])[0]
    if gl:
        nosology = f"{nosology}. В рекомендациях Минздрава: {gl[0]['name']}"
    ob = mol.get("orange_book") or {}
    launch = base["inputs"].get("launch_year") if base else None
    header = [
        _row(
            "",
            "Нозология",
            nosology,
            FACT,
            "ClinicalTrials.gov, клинические рекомендации Минздрава",
        ),
        _row("", "Старт продаж в РФ", launch, ASSUMPTION, src_model),
        _row(
            "",
            "Патент до",
            (ob.get("last_expiry") or "")[:4] or None,
            FACT,
            "FDA Orange Book, патенты США",
        ),
    ]

    # 1–3 механизм, эффективность, конкуренты
    mech = (mol.get("mechanisms") or [{}])[0].get("moa")
    comp = mol.get("competitors") or {}
    if mech and comp:
        mech += (
            ". Одобренных препаратов с этим механизмом в мире нет"
            if not comp.get("n_approved")
            else f". В мире уже одобрено препаратов с этим механизмом: {comp['n_approved']}"
        )
    readout = sec.get("clinical_readout") or {}
    clinical = readout.get("result") or (hyp.get("axes", {}).get("clinical") or {}).get("why")
    rivals = [x.get("name") or x.get("id") for x in (comp.get("top") or [])[:4]]
    devs = ", ".join(c.get("sponsors") or [])
    competitors = "; ".join(
        x
        for x in (
            f"Разработчик: {devs}" if devs else "",
            f"тот же механизм: {', '.join(r.lower() for r in rivals if r)}" if rivals else "",
        )
        if x
    )
    block1 = [
        _row("1", "Преимущество механизма действия", mech, FACT, "ChEMBL, Open Targets"),
        _row("2", "Преимущество эффективности", clinical, FACT, "ClinicalTrials.gov, публикации"),
        _row("3", "Конкуренты и разработчики", competitors, FACT, "ClinicalTrials.gov, ChEMBL"),
    ]

    # 4–6 производство в России
    form = MODALITY_RU.get(c.get("modality"), c.get("modality"))
    if base and base["inputs"].get("mg_per_dose"):
        i = base["inputs"]
        form += f", {i['mg_per_dose']:g} мг {i.get('doses_per_day', 1):g} раза в сутки"
    block2 = [
        _row(
            "4",
            "Доступность субстанции",
            None,
            MISSING,
            "нужны поставщики субстанции и их досье (DMF или CEP)",
        ),
        _row("5", "Особенности формуляции", form, FACT, "тип молекулы по реестрам и ChEMBL"),
        _row(
            "6",
            "Особенности производства",
            f"{tech.get('entry', '')}. {tech.get('route', '')}".strip(". ") if tech else None,
            ASSUMPTION,
            "профиль площадок компании",
        ),
    ]

    # 7–12 воронка пациентов
    pool = share = ours = per_patient = packs = None
    if base:
        i = base["inputs"]
        pool = (scenario_data or {}).get("registry", {}).get("new_registrations") or i.get(
            "annual_new_entries"
        )
        if i.get("access_share") is not None and i.get("uptake_share") is not None:
            share = i["access_share"] * i["uptake_share"]
        pk = _peak(base["result"])
        ours = round(pk["starts"]) if pk["starts"] else None
        packs = round(pk["packs"]) if pk["packs"] else None
        if packs and ours:
            per_patient = round(packs / ours, 1)
    unit = "уп." if base and _peak(base["result"])["physical"] else "условных уп. (месяц лечения)"
    rival_env = (
        f"В России действуют клинические рекомендации «{gl[0]['name']}»"
        if gl
        else (hyp.get("axes", {}).get("competition") or {}).get("why")
    )
    rf_alt = (sec.get("drug_and_regimen") or {}).get("comparator_rf")
    demand_txt, demand_src = _ru_evidence(doc, "demand")
    pool_row = (
        _row(
            "7",
            "Пул пациентов нозологии в год",
            f"{pool:,.0f} чел.".replace(",", " "),
            ASSUMPTION if base and not scenario_data else FACT,
            src_model or "онкостатистика",
        )
        if pool
        else _row("7", "Пул пациентов нозологии в год", demand_txt, FACT, demand_src)
    )
    block3 = [
        pool_row,
        _row(
            "8",
            "Конкурентное окружение",
            f"Лечение в России сейчас: {rf_alt}" if rf_alt else rival_env,
            FACT,
            "проверка по России, клинические рекомендации Минздрава"
            if rf_alt
            else "клинические рекомендации Минздрава, ChEMBL",
        ),
        _row(
            "9",
            "Доля нашего продукта, базовый сценарий",
            f"{share:.0%}" if share is not None else None,
            ASSUMPTION,
            src_model,
        ),
        _row(
            "10",
            "Наши пациенты на пике, базовый",
            f"{ours} чел." if ours else None,
            ASSUMPTION,
            src_model,
        ),
        _row(
            "11",
            "Упаковок на пациента в год",
            f"{per_patient:g} {unit}" if per_patient else None,
            ASSUMPTION,
            src_model,
        ),
        _row(
            "12",
            "Упаковок в год на пике, базовый",
            f"{packs:,} {unit}".replace(",", " ") if packs else None,
            ASSUMPTION,
            src_model,
        ),
    ]

    # 13–16 цена, статусы, каналы, продажи, жизненный цикл
    price = price_label = None
    if base:
        i = base["inputs"]
        if i.get("net_price_per_pack") is not None:
            price, price_label = i["net_price_per_pack"], "за упаковку"
        elif i.get("conventional_price_per_patient_month"):
            price, price_label = i["conventional_price_per_patient_month"], "за месяц лечения"
    pr = ru.get("price")
    jnvlp = None
    if pr is not None:
        jnvlp = (
            f"Да, в реестре предельных цен {pr['n_records']} записей"
            if pr.get("registered")
            else "Нет: в реестре предельных цен ЖНВЛП записей нет"
        )
    peaks = {k: _peak(v["result"]).get("revenue") for k, v in runs.items()}
    sales = None
    if any(v is not None for v in peaks.values()):
        order = [k for k in ("low", "base", "high") if k in peaks]
        vals = [f"{(peaks[k] or 0) / 1e6:,.0f}".replace(",", " ") for k in order]
        names = {"low": "пессим.", "base": "базовый", "high": "оптим."}
        sales = " – ".join(vals) + f" ({'/'.join(names[k] for k in order)})"
    horizon = base["inputs"].get("horizon_years") if base else None
    price_txt, price_src = _ru_evidence(doc, "price")
    access_txt, access_src = _ru_evidence(doc, "access")
    block4 = [
        _row(
            "13",
            "Цена, руб.",
            f"{_rub(price)} {price_label}"
            if price
            else (f"Цены лечения, с которым сравниваем: {price_txt}" if price_txt else None),
            ASSUMPTION if price else FACT,
            src_model if price else price_src,
        ),
        _row(
            "14а",
            "Орфанный перечень",
            None,
            MISSING,
            "нужна сверка с перечнем редких заболеваний Минздрава",
        ),
        _row("14б", "ЖНВЛП", jnvlp, FACT, "реестр предельных цен ЖНВЛП (pots.minzdrav.gov.ru)"),
        _row(
            "14в",
            "Каналы закупок",
            access_txt,
            FACT,
            access_src or "нужны данные госзакупок (zakupki.gov.ru)",
        ),
        _row("15", "Диапазон пиковых продаж, млн руб.", sales, ASSUMPTION, src_model),
        _row(
            "16",
            "Жизненный цикл",
            f"горизонт модели {horizon} года" if horizon else None,
            ASSUMPTION,
            src_model,
        ),
    ]
    conclusion = f"{ROUTE_RU.get(hyp['action'], hyp['action']).capitalize()}. {hyp['main_reason']}"
    return {
        "title": title,
        "header": header,
        "blocks": [
            {"title": "1–3. Механизм, эффективность, конкуренты", "rows": block1},
            {"title": "4–6. Особенности производства в России", "rows": block2},
            {"title": "7–12. Воронка пациентов (РФ)", "rows": block3},
            {"title": "13–16. Цена, статусы, каналы, продажи, жизненный цикл", "rows": block4},
        ],
        "conclusion": conclusion,
    }
