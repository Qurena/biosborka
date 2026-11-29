"""Досье кандидата по пяти разделам кейса: когорта → препарат и схема → клинические
доказательства → годовая потребность РФ → продуктовая гипотеза.

Факты берутся только из событий среза (с URL и тремя датами) и из ручного контекста РФ
(radar_inputs/rf_context.json, у каждого значения — источник). Пробелы перечисляются явно.
LLM-резюме — опция: текст обязан цитировать фрагменты источника дословно (как в Альфа-Хаке).
"""

from __future__ import annotations

from app.radar import market
from app.radar.models import EVENT_TYPES


def build(snapshot: dict, candidate_id: str, rf_context: dict | None = None) -> dict:
    c = snapshot["candidates"][candidate_id]
    ctx = (rf_context or {}).get(candidate_id, {})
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
        gaps.append("Когорта РФ не формализована (стадия, линия, биомаркер, численность)")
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
        gaps.append("Компаратор в текущей практике РФ не указан (клинрекомендации Минздрава)")
    # 3. Доказательства
    evidence = [fact(f"{EVENT_TYPES.get(e['type'], e['type'])}: {e['title']}"
                     + (f" — причина: {e['details'].get('why_stopped')}"
                        if e["type"] == "trial_stopped" else ""), e) for e in evs]
    if not any(e["type"] == "results_posted" for e in evs):
        gaps.append("Нет опубликованных результатов в реестре — нужны публикации/топлайны спонсора")
    # 4. Рынок РФ
    market_block = None
    if ctx.get("market"):
        params = market.from_dict(ctx["market"])
        market_block = {"params": params.to_dict(), "scenarios": market.scenarios(params)}
    else:
        gaps.append("Нет параметров модели рынка РФ (когорта, доступ, цена) — расчёт не выполнен")
    if ctx.get("grls_checked") is None:
        gaps.append("Регистрация в РФ (ГРЛС) не проверена")
    if ctx.get("patents") is None:
        gaps.append("Патентные семьи и статус в РФ/ЕАПВ не проверены "
                    "(Роспатент, ЕАПВ, PATENTSCOPE)")
    for k, ax in s["axes"].items():
        if ax["value"] is None:
            gaps.append(f"Ось «{k}» без данных: {ax['why']}")
    return {
        "candidate": {k: c[k] for k in ("id", "name", "aliases", "modality", "areas",
                                        "max_phase", "sponsors", "countries", "trial_ids")},
        "merge_evidence": c["merge_evidence"],
        "sections": {
            "cohort": cohort,
            "drug_and_regimen": {"trials": trials_unique, "comparator_rf": comparator,
                                 "conditions": c["conditions"]},
            "clinical_evidence": evidence,
            "rf_demand": market_block,
            "product_hypothesis": {
                "action": s["action"], "main_reason": s["main_reason"],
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
    lines += ["", "## 5. Пробелы в данных"] + [f"- {g}" for g in d["gaps"]]
    if d["merge_evidence"]:
        lines += ["", "## Почему записи объединены в одного кандидата"]
        lines += [f"- {m['a']} ↔ {m['b']}: {m['why']}" for m in d["merge_evidence"]]
    return "\n".join(lines) + "\n"
