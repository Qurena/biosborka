"""Досье кандидата по пяти разделам кейса: когорта → препарат и схема → клинические
доказательства → годовая потребность РФ → продуктовая гипотеза.

Факты берутся только из событий среза (с URL и тремя датами) и из ручного контекста РФ
(radar_inputs/rf_context.json, у каждого значения — источник). Пробелы перечисляются явно.
LLM-резюме — опция: текст обязан цитировать фрагменты источника дословно (как в Альфа-Хаке).
"""

from __future__ import annotations

from app.radar import case_reference, market, pharmacoecon
from app.radar.models import EVENT_TYPES


def build(snapshot: dict, candidate_id: str, rf_context: dict | None = None) -> dict:
    c = snapshot["candidates"][candidate_id]
    resolved = case_reference.resolve_context(snapshot["candidates"], rf_context or {})
    ctx = resolved.get(candidate_id, {})
    evs = sorted(
        (snapshot["events"][i] for i in c["event_ids"]),
        key=lambda e: e.get("event_date") or "",
    )
    s = c["score"]
    gaps = []

    def fact(text, ev):
        src = ev["source"]
        return {"text": text, "url": src["url"], "event_date": ev.get("event_date"),
                "published_at": src.get("published_at"), "fetched_at": src.get("fetched_at"),
                "source": src["name"]}

    # 1. Когорта
    cohort = ctx.get("cohort")
    if not cohort:
        gaps.append("Мы ещё не описали российскую группу пациентов: стадию, линию лечения "
                    "и численность.")
    # 2. Препарат и схема
    trials = []
    for e in evs:
        if e["source"]["name"] == "ctgov":
            d = e["details"]
            trials.append({
                "nct_id": d.get("nct_id"), "title": e["title"], "phase": e["phase"],
                "status": d.get("overall_status"), "enrollment": d.get("enrollment"),
                "allocation": d.get("allocation"), "countries": e["countries"],
                "sponsor": e["sponsor"], "url": e["source"]["url"],
            })
    seen, trials_unique = set(), []
    for t in trials:
        if t["nct_id"] not in seen:
            seen.add(t["nct_id"])
            trials_unique.append(t)
    comparator = ctx.get("comparator_rf")
    if not comparator:
        gaps.append("Мы ещё не указали, с каким лечением сравнивать препарат в России.")
    # 3. Доказательства
    evidence = [fact(f"{EVENT_TYPES.get(e['type'], e['type'])}: {e['title']}"
                     + (f" — причина: {e['details'].get('why_stopped')}"
                        if e["type"] == "trial_stopped" else ""), e) for e in evs]
    if not any(e["type"] == "results_posted" for e in evs):
        gaps.append("В реестре нет опубликованных результатов. Нам нужны статьи "
                    "или сообщения спонсора.")
    comparators = case_reference.comparators_for(c["conditions"], [e["title"] for e in evs])
    team_key = ctx.get("team_dossier")
    team = case_reference.team_dossier(team_key) if team_key else None
    demand_block = None
    if ctx.get("demand"):
        allowed = pharmacoecon.DemandInputs.__dataclass_fields__
        inp = pharmacoecon.DemandInputs(**{k: v for k, v in ctx["demand"].items()
                                           if k in allowed})
        demand_block = pharmacoecon.demand(inp)
    # 4. Рынок РФ
    market_block = None
    if ctx.get("market"):
        params = market.from_dict(ctx["market"])
        market_block = {"params": params.to_dict(), "scenarios": market.scenarios(params)}
    elif not demand_block:
        gaps.append("Для расчёта рынка России не хватает числа пациентов, доступа к лечению "
                    "и цены.")
    if demand_block and demand_block["missing"]:
        missing = ", ".join(demand_block["missing"])
        gaps.append(f"В расчёте спроса не заполнены вводы {missing}.")
    if ctx.get("grls_checked") is None:
        gaps.append("Мы ещё не проверили регистрацию в России (ГРЛС).")
    rp_checked = ((snapshot.get("enrichment") or {}).get(candidate_id) or {}).get("rospatent")
    if ctx.get("patents") is None and rp_checked is None:
        gaps.append("Мы ещё не проверили патенты в России и Евразийском патентном ведомстве.")
    for k, ax in s["axes"].items():
        if ax["value"] is None:
            gaps.append(ax["why"])
    return {
        "candidate": {k: c[k] for k in ("id", "name", "aliases", "modality", "areas",
                                        "max_phase", "sponsors", "countries", "trial_ids")},
        "merge_evidence": c["merge_evidence"],
        "scale": s.get("scale"),
        "molecule": (snapshot.get("enrichment") or {}).get(candidate_id),
        "team_dossier": team,
        "watchlist": any(e["details"].get("watchlist") for e in evs),
        "rf_context": {k: v for k, v in ctx.items() if k not in ("market", "demand")},
        "sections": {
            "cohort": cohort,
            "drug_and_regimen": {"trials": trials_unique, "comparator_rf": comparator,
                                 "conditions": c["conditions"]},
            "clinical_evidence": evidence,
            "rf_demand": market_block,
            "rf_demand_monthly": demand_block,
            "comparators": comparators,
            "product_hypothesis": {
                "action": s["action"], "auto_action": s.get("auto_action"),
                "main_reason": s["main_reason"],
                "main_risk": s["main_risk"], "revision_trigger": s["revision_trigger"],
                "score": s["score"], "coverage": s["coverage"], "priority": s["priority"],
                "axes": s["axes"], "stop_factors": s["stop_factors"],
                "rights_and_patents": ctx.get("patents"),
            },
        },
        "gaps": gaps,
        "snapshot": {"label": snapshot["label"], "period": snapshot["period"],
                     "run_at": snapshot["run_at"]},
    }


def to_markdown(d: dict) -> str:
    c, sec = d["candidate"], d["sections"]
    h = sec["product_hypothesis"]
    lines = [
        f"# Досье: {c['name']}",
        f"Алиасы: {', '.join(c['aliases'])} · модальность: {c['modality']} · "
        f"направления: {', '.join(c['areas'])} · макс. фаза: {c['max_phase']}",
        f"Срез: {d['snapshot']['label']} (запуск {d['snapshot']['run_at']})",
        "",
        f"## Рекомендация: **{h['action']}** (приоритет {h['priority']}, балл {h['score']}, "
        f"покрытие данных {h['coverage']})",
        f"- Главное основание: {h['main_reason']}",
        f"- Основной риск: {h['main_risk']}",
        f"- Условие пересмотра: {h['revision_trigger']}",
    ]
    if h["stop_factors"]:
        lines.append(f"- Стоп-факторы: {'; '.join(h['stop_factors'])}")
    lines += ["", "### Оценка по осям", "| Ось | Значение | Основание | Почему |",
              "|---|---|---|---|"]
    for k, ax in h["axes"].items():
        lines.append(f"| {k} | {ax['value'] if ax['value'] is not None else 'нет данных'} | "
                     f"{ax['basis']} | {ax['why']} |")
    lines += ["", "## 1. Когорта пациентов", str(sec["cohort"] or "— (пробел, см. ниже)"),
              "", "## 2. Препарат и схема лечения"]
    for t in sec["drug_and_regimen"]["trials"]:
        lines.append(f"- [{t['nct_id']}]({t['url']}) {t['phase']} · {t['status']} · "
                     f"n={t['enrollment']} · {t['allocation']} · {', '.join(t['countries'])} — "
                     f"{t['title']}")
    lines += [f"- Компаратор в РФ: {sec['drug_and_regimen']['comparator_rf'] or '—'}",
              "", "## 3. Клинические доказательства (дата события / публикации / загрузки)"]
    for f in sec["clinical_evidence"]:
        lines.append(f"- {f['text']} — [{f['source']}]({f['url']}) · {f['event_date']} / "
                     f"{f['published_at']} / {f['fetched_at']}")
    lines += ["", "## 4. Годовая потребность и выручка в РФ"]
    if sec["rf_demand"]:
        for name, sc in sec["rf_demand"]["scenarios"].items():
            y = sc["years"]
            lines.append(f"- {name}: запуск {sc['launch_year']}, год 1 — {y[0]['packs']} уп / "
                         f"{y[0]['revenue_rub']:,} ₽; пик — {max(r['revenue_rub'] for r in y):,} ₽"
                         .replace(",", " "))
    else:
        lines.append("— расчёт не выполнен (нет параметров)")
    if sec.get("rf_demand_monthly"):
        dm = sec["rf_demand_monthly"]
        for y in dm["years"]:
            lines.append(f"- Помесячная модель, {y['year']}: стартов {_num(y['new'])}, "
                         f"пациенто-месяцев {_num(y['patient_months'])}, "
                         f"упаковок {_num(y['packs'])}, оборот {_num(y['revenue_rub'])} ₽")
        for cv in dm.get("conventional") or []:
            lines.append(f"- Условный режим (1 ед. = пациенто-месяц), {cv['year']}: "
                         f"{_num(cv['units'])} ед. → {_num(cv['revenue_rub'])} ₽")
    sc = d.get("scale")
    if sc:
        lines += ["", f"## Очередь экспертизы (шкала 0–100): {sc['s_min']}–{sc['s_max']}, "
                      f"покрытие {sc['coverage_pct']}% → **{sc['action']}** ({sc['admission']})"]
    comp = sec.get("comparators")
    if comp:
        lines += ["", f"## Опорные КИ организаторов ({', '.join(comp['states'])})"]
        lines += [f"- {t['id']} {t['name']} ({t['phase']}, {t['disease_state']}, n={t['n']}): "
                  f"{t['experimental']} vs {t['control']}" for t in comp["trials"]]
    team = d.get("team_dossier")
    if team:
        lines += ["", f"## Досье команды: {team['title']}", team.get("subtitle", "")]
        for st in team.get("steps", []):
            lines.append(f"- **{st['step']}** {st['established']} _(источник: {st['source']})_")
        for r in team.get("rows", []):
            lines.append(f"- **{r['question']}** {r['data']} → {r['implication']}")
    mol = d.get("molecule")
    if mol:
        lines += ["", "## Что мы узнали о молекуле (ChEMBL, Europe PMC, FDA Orange Book)"]
        ch = mol.get("chembl")
        if ch:
            lines.append(f"- Тип: {ch.get('type')}; стадия в мире: {ch.get('max_phase')}; "
                         f"первое одобрение: {ch.get('first_approval') or 'нет'} ({ch.get('url')})")
        for mech in mol.get("mechanisms", [])[:1]:
            lines.append(f"- Механизм: {mech.get('moa')}")
        comp = mol.get("competitors")
        if comp:
            names = ", ".join(x["name"].lower() for x in comp["top"][:6])
            lines.append(f"- С тем же механизмом: {comp['n_late']} препаратов поздних стадий, "
                         f"одобрено {comp['n_approved']} ({names})")
        pubs = mol.get("publications") or {}
        if pubs.get("count"):
            lines.append(f"- Публикаций: {pubs['count']} ({pubs.get('search_url')})")
            lines += [f"  - [{p['title']}]({p['url']}) {p.get('date')}" for p in pubs["items"]]
        rp = mol.get("rospatent")
        if rp:
            lines.append(f"- Роспатент (РФ и ЕАПВ): документов {rp['n_ru_ea']}, "
                         f"выданных патентов {rp['n_granted']}")
            lines += [f"  - [{h['title']}]({h['url']}) {h['office']} {h['kind']} {h['published']}"
                      for h in rp["hits"][:5] if h["office"] in ("RU", "EA")]
        ob = mol.get("orange_book")
        if ob:
            lines.append(f"- Патенты США действуют до {ob['last_expiry']}, всего {ob['n_patents']}")
    lines += ["", "## 5. Пробелы в данных"] + [f"- {g}" for g in d["gaps"]]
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
