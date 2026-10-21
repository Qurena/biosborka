"""Build factual profiles from sparse rows; never infer a person's role or business intent."""

import json
import math
import re

PRODUCTS = {
    "CL_PRODUCT_RKO_MARK": "РКО",
    "CL_PRODUCT_GAR_MARK": "гарантии",
    "CL_PRODUCT_LOA_MARK": "кредитование",
    "CL_PRODUCT_LEA_MARK": "лизинг",
    "CL_PRODUCT_DEP_MARK": "депозиты",
    "CL_PRODUCT_ZPP_MARK": "зарплатный проект",
    "FACTORING_MARK": "факторинг",
}


def field(row, name):
    """Only case/underscore aliases, not semantic guesses about unknown columns."""
    key = name.replace("_", "").casefold()
    value = next(
        (str(v).strip() for k, v in row.items() if k.replace("_", "").casefold() == key), ""
    )
    return "" if value.casefold() in {"nan", "none", "null"} else value


def number(value):
    if value in (None, ""):
        return None
    try:
        result = float(str(value).replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def build_profile(company, recipient=None, role=None, role_source=None):
    industry = field(company, "MAINOKVED_NAME")
    revenue = number(field(company, "REVENUE_COMPANY"))
    if revenue is not None and (revenue <= 0 or revenue == 1000):
        revenue = None  # Official Q&A: 1000 is a placeholder, not a measured turnover.
    if role and role_source != "explicit_demo_selection":
        raise ValueError("A role needs explicit selection; a person-company link is insufficient")
    return {
        "company_id": field(company, "SYNTHETIC_U"),
        "industry_code": field(company, "MAINOKVED_CODE") or None,
        "industry": industry or None,
        "service_city": field(company, "CityName") or None,
        "service_region": field(company, "RCName") or None,
        "company_city": field(company, "CITY") or None,
        "company_region": field(company, "REGION") or None,
        "revenue_2025_rub": revenue,
        "group_id": field(company, "GROUP_ID") or None,
        "client_status": field(company, "CL_TYPE") or None,
        "known_products": [
            label for col, label in PRODUCTS.items() if number(field(company, col)) == 1
        ],
        "age_band": field(company, "COMPANY_AGE_YEARS_GRADATION") or None,
        "employee_bands": {
            "fns": field(company, "AMOUNT_WORKERS_FNS_GRADATION") or None,
            "spark": field(company, "AMOUNT_WORKERS_SPARK_GRADATION") or None,
        },
        "customs_flag": number(field(company, "FTS_FLAG")),
        "customs_countries": [
            c.strip() for c in field(company, "FTS_COUNTRY_NAME").split(",") if c.strip()
        ],
        "ownership_form": field(company, "OKFS_NAME") or None,
        "legal_type": field(company, "ORG_TYPE") or None,
        "key_owner_information_flag_raw": field(company, "NEGATIVEMARK") or None,
        "lifecycle_label_raw": field(company, "ECO_MARK_LABEL") or None,
        "recipient_id": field(recipient or {}, "SYNTHETIC_F") or None,
        "recipient_role": role or None,
        "recipient_role_source": role_source if role else None,
        "limitations": [
            "Реальное название компании неизвестно.",
            "CITY/REGION — регистрация компании, не доказанная география производства или сбыта. "
            "Описание географии физлица в PDF и Q&A расходится; она не используется для отбора.",
            "Страны ФТС не показывают импорт/экспорт, товар, объём или валюту. "
            "Список стран при FTS_FLAG=0 нельзя выдавать за подтверждённую текущую торговлю.",
            "Связь физлица с компанией не доказывает должность, владение или личные интересы.",
            "Продукт банка не раскрывает размер задолженности, ставку "
            "или потребность в новом продукте.",
            "Платёж показывает финансовое взаимодействие, не договорную роль контрагента.",
        ],
    }


def profile_text(profile, variant="industry"):
    """No question, invented intent, anonymous IDs or guessed role enters semantic retrieval."""
    if not profile["industry"]:
        return ""  # Insufficient evidence; avoid arbitrary personalized Top-5.
    if variant == "full-context":
        omitted = {
            "company_id",
            "group_id",
            "recipient_id",
            "recipient_selection",
            "recipient_other_company_ids",
        }
        return json.dumps(
            {k: v for k, v in profile.items() if k not in omitted},
            ensure_ascii=False,
            sort_keys=True,
        )
    parts = [f"Вид деятельности компании: {profile['industry']}."]
    if variant == "core":
        core = re.sub(r"^Торговля\s+(?:оптовая|розничная)\s+", "", profile["industry"], flags=re.I)
        core = re.sub(r",?\s*кроме деятельности агентов.*$", "", core, flags=re.I)
        core = re.sub(r",?\s*в том числе деятельность.*$", "", core, flags=re.I)
        core = re.sub(r"\s+в (?:не)?специализированных магазинах$", "", core, flags=re.I)
        return core.strip()
    if variant == "facts":
        if profile["known_products"]:
            parts.append(
                "Банковские продукты компании: " + ", ".join(profile["known_products"]) + "."
            )
        if profile["customs_flag"] == 1 and profile["customs_countries"]:
            parts.append("Страны в данных ФТС: " + ", ".join(profile["customs_countries"]) + ".")
            parts.append("Направления торговли и валюты расчётов неизвестны.")
        parts.append(
            "Наличие продукта не раскрывает условия договора и потребность в новом продукте."
        )
    elif variant == "business":
        if profile["company_city"]:
            parts.append(f"Город регистрации: {profile['company_city']}.")
        if profile["company_region"]:
            parts.append(f"Регион регистрации: {profile['company_region']}.")
        if profile["service_city"]:
            parts.append(f"Город банковского обслуживания: {profile['service_city']}.")
        if profile["service_region"]:
            parts.append(f"Регион банковского обслуживания: {profile['service_region']}.")
    elif variant == "countries":
        if profile["customs_flag"] == 1 and profile["customs_countries"]:
            parts.append(
                "В данных ФТС указаны страны: " + ", ".join(profile["customs_countries"]) + "."
            )
            parts.append("Направление торговли не указано.")
    elif variant == "financial-links":
        for direction, label in (("outgoing", "исходящих"), ("incoming", "входящих")):
            sectors = (
                profile.get("financial_links", {})
                .get(direction, {})
                .get("sector_shares_of_all_nonself_flow", [])
            )
            for sector in sectors[:3]:
                parts.append(f"Отрасль участника {label} платежей: {sector['industry']}.")
        parts.append("Договорные роли участников платежей неизвестны.")
    elif variant != "industry":
        raise ValueError("Unknown profile variant")
    return " ".join(parts)
