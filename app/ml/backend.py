"""Read backend data without changing its schema or recreating news identifiers."""

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import text

PRODUCTS = {
    "rko": "РКО",
    "gar": "гарантии",
    "loa": "кредитование",
    "lea": "лизинг",
    "dep": "депозиты",
    "zpp": "зарплатный проект",
}
ROLES = {"CEO": "генеральный директор", "CFO": "финансовый директор", "OWNER": "собственник"}
NEWS_FIELDS = {"id", "title", "text", "source", "url", "published_at"}


def fingerprint(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def revenue(value):
    if value is None:
        return None
    number = Decimal(str(value))
    return number if number.is_finite() and number > 0 and number != 1000 else None


def company_record(row):
    amount = revenue(row["revenue_company"])
    products = [name for key, name in PRODUCTS.items() if row.get(f"cl_product_{key}_mark")]
    if row.get("factoring_mark"):
        products.append("факторинг")
    return {
        "synthetic_u": row["synthetic_u"],
        "group_id": row["group_id"] or None,
        "cl_type": row["cl_type"],
        "industry_code": row["mainokved_code"] or None,
        "industry": row["mainokved_name"] or None,
        "revenue_2025_rub": str(amount) if amount is not None else None,
        "registration_city": row["city"] or None,
        "registration_region": row["region"] or None,
        "known_products": products,
        "customs_flag": bool(row["fts_flag"]),
        "customs_countries": sorted(
            {c.strip() for c in (row["fts_country_name"] or "").split(",") if c.strip()}
        ),
        "age_band": row.get("company_age_years_gradation"),
        "employee_band": row.get("amount_workers_fns_gradation"),
    }


def group_summary(rows):
    """Count unique legal entities; missing revenue is not zero or consolidated turnover."""
    if len({r["synthetic_u"] for r in rows}) != len(rows):
        raise ValueError("Duplicate company IDs in the group")
    amounts = [revenue(row["revenue_company"]) for row in rows]
    known = sum((value for value in amounts if value is not None), Decimal(0))
    missing = sum(value is None for value in amounts)
    industries = {}
    for row in rows:
        key = (row["mainokved_code"] or "", row["mainokved_name"] or "")
        industries.setdefault(key, []).append(row["synthetic_u"])
    return {
        "company_count": len(rows),
        "known_revenue_2025_rub": str(known) if len(rows) > missing else None,
        "missing_revenue_count": missing,
        "revenue_complete": missing == 0,
        "revenue_aggregation": "sum_of_known_entity_revenue_not_consolidated",
        "large_business": "yes" if known > 15_000_000_000 else ("unknown" if missing else "no"),
        "industries": [
            {"code": key[0] or None, "name": key[1] or None, "company_ids": sorted(ids)}
            for key, ids in sorted(industries.items())
        ],
    }


def payment_summary(connection, members, group_members=None):
    rows = connection.execute(
        text("""
        WITH classified AS (
          SELECT CASE WHEN p.payer=p.beneficiary THEN 'self'
                      WHEN p.payer=ANY(:group_members) AND p.beneficiary=ANY(:group_members)
                      THEN 'internal'
                      WHEN p.payer=ANY(:members) THEN 'outgoing' ELSE 'incoming' END AS direction,
                 CASE WHEN p.payer=ANY(:members)
                      THEN p.beneficiary ELSE p.payer END AS counterparty,
                 CASE WHEN p.payer=ANY(:members)
                      THEN b.mainokved_name ELSE a.mainokved_name END AS industry,
                 CASE WHEN p.payer=ANY(:members) THEN b.region ELSE a.region END AS region,
                 (CASE WHEN p.payer=ANY(:members)
                       THEN b.synthetic_u ELSE a.synthetic_u END) IS NOT NULL AS known,
                 p.pay_amt, p.pay_cnt
          FROM payments p
          LEFT JOIN companies a ON a.synthetic_u=p.payer
          LEFT JOIN companies b ON b.synthetic_u=p.beneficiary
          WHERE p.payer=ANY(:members) OR p.beneficiary=ANY(:members)
        )
        SELECT direction, industry, region, known, SUM(pay_amt) AS amount,
               SUM(pay_cnt) AS operations, COUNT(DISTINCT counterparty) AS counterparties
        FROM classified GROUP BY direction, industry, region, known
        ORDER BY direction, industry NULLS LAST, region NULLS LAST
        """),
        {"members": members, "group_members": group_members or members},
    ).mappings()
    result = {
        "covered_company_ids": list(members),
        "period": "С 1 января; год и конец периода не подтверждены, дат отдельных операций нет.",
        "self_transfer_rub": "0",
        "intragroup_rub": "0",
        "incoming": {"amount_rub": "0", "unknown_counterparty_amount_rub": "0", "sectors": []},
        "outgoing": {"amount_rub": "0", "unknown_counterparty_amount_rub": "0", "sectors": []},
        "relationship_type": "unknown; financial links do not prove supplier/customer roles",
    }
    for row in rows:
        amount = row["amount"]
        if row["direction"] in {"self", "internal"}:
            key = "self_transfer_rub" if row["direction"] == "self" else "intragroup_rub"
            result[key] = str(Decimal(result[key]) + amount)
            continue
        flow = result[row["direction"]]
        flow["amount_rub"] = str(Decimal(flow["amount_rub"]) + amount)
        if not row["known"]:
            flow["unknown_counterparty_amount_rub"] = str(
                Decimal(flow["unknown_counterparty_amount_rub"]) + amount
            )
        flow["sectors"].append(
            {
                "industry": row["industry"],
                "region": row["region"],
                "amount_rub": str(amount),
                "operation_count": int(row["operations"]),
                "counterparty_count": row["counterparties"],
            }
        )
    return result


def load_profile(connection, selected_company_id, role):
    if role not in ROLES:
        raise ValueError("Role must be explicitly selected: CEO, CFO or OWNER")
    if selected_company_id == "U_428697":
        raise ValueError("Quarantined company")
    selected = (
        connection.execute(
            text("SELECT * FROM companies WHERE synthetic_u=:id"), {"id": selected_company_id}
        )
        .mappings()
        .one_or_none()
    )
    if selected is None or selected["cl_type"] != "CLIENT":
        raise ValueError("PROFILE_NOT_ELIGIBLE: selected company must be an existing CLIENT")
    if selected["group_id"]:
        members = (
            connection.execute(
                text(
                    "SELECT * FROM companies WHERE group_id=:id "
                    "AND synthetic_u!='U_428697' ORDER BY synthetic_u"
                ),
                {"id": selected["group_id"]},
            )
            .mappings()
            .all()
        )
    else:
        members = [selected]
    business = {
        "selected_company_id": selected_company_id,
        "group_id": selected["group_id"] or None,
        "members_complete": True,
        "companies": [company_record(row) for row in members],
        "group": group_summary(members),
        "financial_links": payment_summary(
            connection, [selected_company_id], [r["synthetic_u"] for r in members]
        ),
        "limitations": [
            "Names of real companies and person positions are not provided.",
            "Group membership is not access authorization; caller must authorize selection.",
            "Registration and service geography do not prove operations or sales locations.",
            "Customs countries do not show import/export direction, assortment or currencies.",
            "Products do not disclose balances, pricing or demand for a new product.",
            "NEGATIVEMARK is excluded because its interpretation is not established.",
        ],
    }
    return {
        **business,
        "profile_hash": fingerprint(business),
        "recipient_role": role,
        "recipient_role_source": "explicit_demo_selection",
    }


def normalize_news(row):
    if set(row) != NEWS_FIELDS:
        raise ValueError("Backend news must have six fields, including the original UUID")
    normalized = dict(row)
    normalized["id"] = str(UUID(str(row["id"])))
    for key in ("title", "text", "source", "url"):
        if not isinstance(row[key], str) or not row[key].strip():
            raise ValueError(f"Missing news field: {key}")
    url = urlsplit(row["url"])
    if url.scheme not in {"http", "https"} or not url.hostname or url.username:
        raise ValueError("Invalid source URL")
    published = row["published_at"]
    if isinstance(published, str):
        published = datetime.fromisoformat(published)
    if published.utcoffset() is None:
        raise ValueError("A news timestamp needs a timezone")
    normalized["published_at"] = published.astimezone(UTC).isoformat()
    return normalized


def read_news_jsonl(path):
    rows = [
        normalize_news(json.loads(line))
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    if len({row["id"] for row in rows}) != len(rows) or len({row["url"] for row in rows}) != len(
        rows
    ):
        raise ValueError("Duplicate news UUID or URL in the backend snapshot")
    return rows


def load_news(connection, since, until):
    if since.utcoffset() is None or until.utcoffset() is None or since > until:
        raise ValueError("Invalid timezone-aware news window")
    rows = connection.execute(
        text("""SELECT id,title,text,source,url,published_at FROM news
                WHERE published_at>=:since AND published_at<=:until
                ORDER BY published_at DESC,url"""),
        {"since": since, "until": until},
    ).mappings()
    return [normalize_news(row) for row in rows]
