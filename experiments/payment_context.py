"""Summarize observed financial links without calling them suppliers or customers."""

from collections import defaultdict

from experiments.profiles import field, number


def payment_context(payments, selected_ids, companies):
    flows = {
        key: {"incoming": {}, "outgoing": {}, "self_transfer_rub": 0.0} for key in selected_ids
    }
    seen = set()
    for row in payments:
        payer, beneficiary = field(row, "PAYER"), field(row, "BENEFICIARY")
        if payer not in flows and beneficiary not in flows:
            continue
        pair = (payer, beneficiary)
        if pair in seen:
            raise ValueError("Duplicate selected payment pair; use the cleaned CSV")
        seen.add(pair)
        amount, count = number(field(row, "PAY_AMT")), number(field(row, "PAY_CNT"))
        if amount is None or amount < 0 or count is None or count < 0:
            raise ValueError("Invalid payment aggregate")
        if payer == beneficiary:
            flows[payer]["self_transfer_rub"] += amount
            continue
        for own, other, direction in (
            (payer, beneficiary, "outgoing"),
            (beneficiary, payer, "incoming"),
        ):
            if own in flows:
                flows[own][direction][other] = {"rub": amount, "count": count}
    for own, profile in flows.items():
        for direction in ("incoming", "outgoing"):
            edges = profile[direction]
            total = sum(e["rub"] for e in edges.values())
            sectors = defaultdict(float)
            known = 0.0
            for other, edge in edges.items():
                sector = field(companies.get(other, {}), "MAINOKVED_NAME")
                if sector:
                    sectors[sector] += edge["rub"]
                    known += edge["rub"]
            profile[direction] = {
                "nonself_total_rub": total,
                "counterparty_count": len(edges),
                "known_industry_amount_coverage": known / total if total else None,
                "sector_shares_of_all_nonself_flow": [
                    {"industry": sector, "share": amount / total}
                    for sector, amount in sorted(sectors.items(), key=lambda pair: -pair[1])
                ]
                if total
                else [],
                "meaning": "Финансовое взаимодействие; договорная роль не установлена.",
            }
        profile["period"] = "С 1 января по пояснению организаторов; даты операций отсутствуют."
    return flows
