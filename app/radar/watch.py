# ruff: noqa: E501
"""Подписки на молекулы, оповещения о ключевых событиях и утренний дайджест.

Список подписок общий для всей команды: все, кто принимает решение, видят одно и то же.
Каждую ночь сервер собирает свежий срез (scripts/daily_update.py) и сравнивает его со
вчерашним. Оповещение создаётся только на ключевое событие, чтобы не было информационного
шума: опубликованы результаты, исследование остановлено (остановка по деловой причине
отмечается как финансовый сигнал), решение регулятора, новое исследование II или III фазы,
изменился совет, приоритет сдвинулся на 3 балла и больше, вышла публикация, появились
патентные документы в России и ЕАЭС или аналог с той же мишенью. Каждое оповещение объясняет,
как событие изменило приоритет.
"""

from __future__ import annotations

import json
import os
import tempfile
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from app.radar import competitors
from app.radar.events import interpret_stop

ROOT = Path(__file__).resolve().parents[2]
WATCH_DIR = ROOT / "data" / "watch"
PRIORITY_STEP = 3.0
LATE_PHASES = ("Phase 2", "Phase 2/3", "Phase 3")
AXIS_RU = {
    "clinical": "клиника",
    "competition": "конкуренты",
    "rf_need": "доступ в РФ",
    "rights": "права",
    "feasibility": "исполнение",
}
ROUTE_RU = {
    "разработка": "своя разработка",
    "лицензирование": "лицензия",
    "производство": "производство",
    "наблюдать": "ждать данных",
    "снизить приоритет": "отложить",
}


def _route(action: str | None) -> str:
    return ROUTE_RU.get(action, action or "нет данных")


def _path(name: str) -> Path:
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    return WATCH_DIR / name


def _read(name: str, default):
    p = _path(name)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _write(name: str, data) -> None:
    p = _path(name)
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


# ---------- подписки ----------


def subscriptions() -> list[dict]:
    return _read("subscriptions.json", [])


MODES = ("all", "key")  # все изменения досье или только ключевые события


def subscribe(cid: str, name: str, mode: str | None = None) -> list[dict]:
    """Подписаться или сменить режим. Дата подписки сохраняется."""
    old = next((s for s in subscriptions() if s["id"] == cid), None) or {}
    subs = [s for s in subscriptions() if s["id"] != cid]
    mode = mode if mode in MODES else old.get("mode", "all")
    subs.append(
        {
            "id": cid,
            "name": name or old.get("name") or cid,
            "added_at": old.get("added_at") or now_iso(),
            "mode": mode,
        }
    )
    _write("subscriptions.json", subs)
    return subs


def modes() -> dict[str, str]:
    return {s["id"]: s.get("mode", "all") for s in subscriptions()}


def unsubscribe(cid: str) -> list[dict]:
    subs = [s for s in subscriptions() if s["id"] != cid]
    _write("subscriptions.json", subs)
    return subs


# ---------- оповещения ----------


def _axis_changes(before: dict, after: dict) -> list[str]:
    out = []
    for k, label in AXIS_RU.items():
        a = (before.get("axes") or {}).get(k, {}).get("value")
        b = (after.get("axes") or {}).get(k, {}).get("value")
        if a != b and not (a is None and b is None):
            fa = "нет данных" if a is None else f"{a:.2f}".replace(".", ",")
            fb = "нет данных" if b is None else f"{b:.2f}".replace(".", ",")
            out.append(f"{label} {fa} → {fb}")
    return out


def _event_alert(e: dict, c: dict) -> dict | None:
    """Ключевое событие → оповещение; второстепенные события пропускаются."""
    t, phase = e["type"], e.get("phase") or ""
    if t == "results_posted":
        return {
            "kind": "results",
            "severity": "high",
            "title": "Опубликованы результаты исследования",
        }
    if t == "trial_stopped":
        st = interpret_stop((e.get("details") or {}).get("why_stopped"))
        if st["primary"] in ("business", "sponsor_decision") or "business" in st["labels"]:
            return {
                "kind": "finance",
                "severity": "high",
                "title": "Финансовый сигнал: исследование остановлено по деловой причине",
            }
        return {"kind": "stopped", "severity": "high", "title": "Исследование остановлено"}
    if t == "new_indication":
        return {
            "kind": "indication",
            "severity": "high",
            "title": "Повод вернуться: регулятор одобрил новое показание",
        }
    if t in ("approval", "rejection", "submission"):
        what = {
            "approval": "одобрение",
            "new_indication": "новое показание",
            "rejection": "отказ",
            "submission": "подача заявки",
        }[t]
        return {"kind": "regulatory", "severity": "high", "title": f"Решение регулятора: {what}"}
    if t == "trial_registered" and phase in LATE_PHASES:
        return {
            "kind": "new_trial",
            "severity": "medium",
            "title": f"Новое исследование, фаза {phase.replace('Phase ', '')}",
        }
    if t == "enrollment_started" and phase in ("Phase 2/3", "Phase 3"):
        return {
            "kind": "enrollment",
            "severity": "medium",
            "title": f"Начат набор в исследование фазы {phase.replace('Phase ', '')}",
        }
    return None


def _knowledge_alerts(prev: dict, cur: dict, cid: str, base: dict, day: str) -> list[dict]:
    """Новые публикации, патентные документы и аналоги по данным обогащения двух срезов."""
    pe = (prev.get("enrichment") or {}).get(cid) or {}
    ce = (cur.get("enrichment") or {}).get(cid) or {}
    out = []
    # публикации: сравниваем, только когда оба среза их собирали
    if pe.get("publications") and ce.get("publications"):
        seen = {x.get("url") for x in pe["publications"].get("items") or []}
        new = [x for x in ce["publications"].get("items") or [] if x.get("url") not in seen]
        if new:
            more = f" И ещё {len(new) - 1}." if len(new) > 1 else ""
            out.append(
                {
                    **base,
                    "id": f"{day}:{cid}:pub",
                    "kind": "publication",
                    "severity": "medium",
                    "title": f"Новая публикация{'' if len(new) == 1 else ' (' + str(len(new)) + ')'}",
                    "text": f"{new[0].get('title', '')} {new[0].get('journal') or ''}.{more}".strip(),
                    "url": new[0].get("url"),
                }
            )
    pr, cr = pe.get("rospatent"), ce.get("rospatent")
    if pr and cr and (cr.get("n_ru_ea") or 0) > (pr.get("n_ru_ea") or 0):
        out.append(
            {
                **base,
                "id": f"{day}:{cid}:patent",
                "kind": "patent",
                "severity": "high",
                "title": "Новые патентные документы в России и ЕАЭС",
                "text": f"Документов было {pr.get('n_ru_ea') or 0}, стало {cr['n_ru_ea']}. Юристу проверить притязания.",
                "url": cr.get("url"),
            }
        )
    pc, cc = pe.get("competitors"), ce.get("competitors")
    if pc and cc and pc.get("target") == cc.get("target"):
        old = {x["id"] for x in pc.get("top") or []}
        new = [x["name"] for x in cc.get("top") or [] if x["id"] not in old]
        if new or (cc.get("n_late") or 0) > (pc.get("n_late") or 0):
            out.append(
                {
                    **base,
                    "id": f"{day}:{cid}:analog",
                    "kind": "analog",
                    "severity": "medium",
                    "title": "Аналог с той же мишенью",
                    "text": (f"{', '.join(new)}. " if new else "")
                    + f"Аналогов на поздней стадии: {cc.get('n_late') or 0}.",
                    "url": cc.get("url"),
                }
            )
    # в радаре появилась другая молекула с той же мишенью
    targets = {m.get("target") for m in ce.get("mechanisms") or [] if m.get("target")}
    if targets:
        names = []
        for oid, oe in (cur.get("enrichment") or {}).items():
            if oid == cid or oid in prev["candidates"]:
                continue
            if targets & {m.get("target") for m in oe.get("mechanisms") or []}:
                names.append(cur["candidates"].get(oid, {}).get("name", oid))
        if names:
            out.append(
                {
                    **base,
                    "id": f"{day}:{cid}:radar-analog",
                    "kind": "analog",
                    "severity": "medium",
                    "title": "В радаре новая молекула с той же мишенью",
                    "text": ", ".join(sorted(names)[:5]) + ".",
                    "url": None,
                }
            )
    return out


def _revisit_alerts(prev: dict, cur: dict, cid: str, base: dict, day: str) -> list[dict]:
    """Поводы вернуться к молекуле: новые клинические рекомендации, новое показание."""
    out = []
    a, b = prev["candidates"][cid], cur["candidates"][cid]

    def norm(xs):
        return {
            competitors._cond(x): x
            for x in xs or []
            if x and not competitors.GENERIC.match(competitors._cond(x))
        }

    old, new = norm(a.get("conditions")), norm(b.get("conditions"))
    added = [new[k] for k in new if k not in old and not competitors._same_disease({k}, set(old))]
    if old and added:
        out.append(
            {
                **base,
                "id": f"{day}:{cid}:indication",
                "kind": "indication",
                "severity": "high",
                "title": "Повод вернуться: новое показание в исследованиях",
                "text": ", ".join(added[:4]) + ".",
                "url": None,
            }
        )
    pr = ((prev.get("enrichment") or {}).get(cid) or {}).get("ru") or {}
    cr = ((cur.get("enrichment") or {}).get(cid) or {}).get("ru") or {}
    if "guidelines" in pr and "guidelines" in cr:
        was = {g["id"]: g.get("published") for g in pr["guidelines"] or []}
        fresh = [g for g in cr["guidelines"] or [] if g["id"] not in was]
        upd = [
            g
            for g in cr["guidelines"] or []
            if g["id"] in was and (g.get("published") or "") > (was[g["id"]] or "")
        ]
        if fresh or upd:
            what = (
                "новые клинические рекомендации Минздрава"
                if fresh
                else "обновлены клинические рекомендации Минздрава"
            )
            out.append(
                {
                    **base,
                    "id": f"{day}:{cid}:guideline",
                    "kind": "guideline",
                    "severity": "high",
                    "title": "Повод вернуться: " + what,
                    "text": "; ".join(x.get("name") or "" for x in (fresh + upd)[:3])
                    + ". Проверить, вошли ли в них вещество или его класс.",
                    "url": (fresh or upd)[0].get("url"),
                }
            )
    return out


def _competitor_alerts(prev: dict, cur: dict, cid: str, base: dict, day: str) -> list[dict]:
    """Важные события конкурентов, которых не было во вчерашнем срезе."""
    acts = competitors.activity(cur, cid, limit=200)
    new = [x for x in acts["items"] if x["event_id"] not in prev["events"]]
    if not new:
        return []
    lines = [
        f"{x['name']}: {x['event']}"
        + (f", {x['phase'].replace('Phase ', 'фаза ')}" if x.get("phase") else "")
        for x in new[:3]
    ]
    more = f" И ещё {len(new) - 3}." if len(new) > 3 else ""
    return [
        {
            **base,
            "id": f"{day}:{cid}:competitors",
            "kind": "competitor",
            "severity": "medium",
            "title": f"Активность конкурентов: событий {len(new)}",
            "text": "; ".join(lines) + "." + more,
            "url": new[0]["url"],
        }
    ]


def _change_alert(
    a: dict, b: dict, cur: dict, cid: str, base: dict, day: str, covered: set[str], why: str
) -> dict | None:
    """Любое другое изменение досье одной сводкой: для подписок в режиме «все изменения»."""
    parts = []
    old_ids = set(a.get("event_ids") or [])
    rest = [
        cur["events"][e]
        for e in b["event_ids"]
        if e not in old_ids and e not in covered and e in cur["events"]
    ]
    if rest:
        kinds = sorted({competitors.TYPE_RU.get(e["type"], e["type"]) for e in rest})
        parts.append(f"новых записей в реестрах {len(rest)} ({', '.join(kinds)})")
    pa, pb = (a.get("score") or {}).get("priority"), b["score"].get("priority")
    if pa is not None and pb is not None and 0.5 <= abs(pb - pa) < PRIORITY_STEP:
        parts.append(f"приоритет {pa:.0f} → {pb:.0f}")
    if why:
        parts.append("оценки по направлениям: " + why)
    if not parts:
        return None
    text = "; ".join(parts)
    return {
        **base,
        "id": f"{day}:{cid}:change",
        "kind": "change",
        "severity": "low",
        "title": "Изменения в досье",
        "text": text[0].upper() + text[1:] + ".",
        "url": None,
    }


def compute_alerts(
    prev: dict, cur: dict, ids: list[str], day: str, mode_by_id: dict | None = None
) -> list[dict]:
    """Оповещения по подпискам: новые ключевые события, смена совета, сдвиг приоритета."""
    out = []
    for cid in ids:
        a, b = prev["candidates"].get(cid), cur["candidates"].get(cid)
        if not b:
            continue
        sa, sb = (a or {}).get("score") or {}, b["score"]
        pa, pb = sa.get("priority"), sb.get("priority")
        why = "; ".join(_axis_changes(sa, sb)) if a else ""
        effect = (
            f"Приоритет {pa:.0f} → {pb:.0f}."
            if pa is not None and pb is not None and abs(pb - pa) >= 0.5
            else "Приоритет не изменился."
        )
        base = {
            "date": day,
            "molecule_id": cid,
            "name": b["name"],
            "priority_before": pa,
            "priority_after": pb,
        }
        tail = f" Что изменилось: {why}." if why else ""
        new_events = [e for e in b["event_ids"] if e not in set((a or {}).get("event_ids") or [])]
        covered: set[str] = set()
        for eid in new_events:
            e = cur["events"].get(eid)
            if not e:
                continue
            al = _event_alert(e, b)
            if al:
                covered.add(eid)
                out.append(
                    {
                        **base,
                        **al,
                        "id": f"{day}:{cid}:{eid}",
                        "text": f"{e.get('title', '')}. {effect}{tail}",
                        "url": (e.get("source") or {}).get("url"),
                    }
                )
        n_before = len(out)
        if a:
            out.extend(_knowledge_alerts(prev, cur, cid, base, day))
            out.extend(_revisit_alerts(prev, cur, cid, base, day))
            out.extend(_competitor_alerts(prev, cur, cid, base, day))
        if a and sa.get("action") != sb.get("action"):
            out.append(
                {
                    **base,
                    "id": f"{day}:{cid}:route",
                    "kind": "route",
                    "severity": "high",
                    "title": f"Изменился совет: {_route(sa.get('action'))} → {_route(sb['action'])}",  # noqa: E501
                    "text": f"{sb.get('main_reason', '')} {effect}".strip(),
                    "url": None,
                }
            )
        elif a and pa is not None and pb is not None and abs(pb - pa) >= PRIORITY_STEP:
            up = pb > pa
            out.append(
                {
                    **base,
                    "id": f"{day}:{cid}:priority",
                    "kind": "priority",
                    "severity": "medium",
                    "title": f"Приоритет {'вырос' if up else 'снизился'} на {abs(pb - pa):.0f}",
                    "text": f"{effect} Что изменилось: {why or 'новые события в реестрах'}.",
                    "url": None,
                }
            )
        if a and (mode_by_id or {}).get(cid, "all") == "all":
            mine = {x["kind"] for x in out[n_before:]}
            ch = _change_alert(
                a, b, cur, cid, base, day, covered, "" if mine & {"route", "priority"} else why
            )
            if ch:
                out.append(ch)
    return out


def save_alerts(new: list[dict]) -> list[dict]:
    have = _read("alerts.json", [])
    known = {a["id"] for a in have}
    merged = [a for a in new if a["id"] not in known] + have
    _write("alerts.json", merged[:2000])
    return merged


def alerts(limit: int = 200) -> list[dict]:
    return _read("alerts.json", [])[:limit]


# ---------- дайджест ----------


def build_digest(prev: dict, cur: dict, day: str, sub_alerts: list[dict], law: list[dict]) -> dict:
    """Самые сильные изменения за сутки по всему срезу и по подпискам."""
    moves = []
    for cid, c in cur["candidates"].items():
        if not c.get("eligible", True):
            continue
        a = prev["candidates"].get(cid)
        if not a:
            continue
        d = c["score"]["priority"] - a["score"]["priority"]
        if abs(d) >= PRIORITY_STEP or a["score"]["action"] != c["score"]["action"]:
            moves.append(
                {
                    "id": cid,
                    "name": c["name"],
                    "before": a["score"]["priority"],
                    "after": c["score"]["priority"],
                    "delta": round(d, 1),
                    "route_before": a["score"]["action"],
                    "route_after": c["score"]["action"],
                }
            )
    moves.sort(key=lambda m: -abs(m["delta"]))
    new_release = [c for c in cur.get("release", []) if c not in prev.get("release", [])]
    return {
        "date": day,
        "snapshot": cur.get("id") or "",
        "previous": prev.get("id") or "",
        "alerts": sub_alerts,
        "moves": moves[:12],
        "new_in_release": [{"id": c, "name": cur["candidates"][c]["name"]} for c in new_release],
        "patent_law": law[:8],
    }


def save_digest(d: dict) -> None:
    _write(f"digest_{d['date']}.json", d)
    _write("digest_latest.json", d)


def latest_digest() -> dict | None:
    return _read("digest_latest.json", None)


# ---------- патентное право ----------


def merge_patent_law(items: list[dict], day: str) -> tuple[list[dict], list[dict]]:
    """Сохранить ленту; вернуть (вся лента, новые за сутки). Первая загрузка новыми не считается."""
    have = _read("patent_law.json", [])
    first_run = not have
    known = {x["id"] for x in have}
    fresh = [{**x, "first_seen": day} for x in items if x["id"] not in known]
    merged = fresh + have
    _write("patent_law.json", merged[:500])
    return merged, ([] if first_run else fresh)


def patent_law(limit: int = 100) -> list[dict]:
    return _read("patent_law.json", [])[:limit]


# ---------- доставка ----------

SEV_MARK = {"high": "Важно", "medium": "Заметно", "low": "Изменение"}


def notify(items: list[dict], site: str | None = None) -> int:
    """Отправить оповещения в Telegram, если на сервере заданы бот и чат.

    TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID хранятся в secrets.env сервера, в git их нет.
    Без них функция ничего не делает: оповещения и так видны на сайте.
    """
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat or not items:
        return 0
    site = site or os.environ.get("RADAR_SITE_URL", "")
    lines = []
    for a in items[:20]:
        lines.append(f"{SEV_MARK.get(a.get('severity'), '')}. {a['name']}: {a['title']}")
        if a.get("text"):
            lines.append(a["text"][:300])
        if a.get("url"):
            lines.append(a["url"])
        lines.append("")
    if len(items) > 20:
        lines.append(f"И ещё {len(items) - 20}.")
    if site:
        lines.append(site.rstrip("/") + "/#/watch")
    data = urllib.parse.urlencode(
        {"chat_id": chat, "text": chr(10).join(lines)[:4000], "disable_web_page_preview": "true"}
    ).encode()
    try:
        urllib.request.urlopen(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20
        ).read()
    except Exception as exc:  # доставка не должна ронять обновление
        print(f"Telegram недоступен: {type(exc).__name__}")
        return 0
    return len(items)
