"""Проверка подписок в течение дня: запускается таймером каждые 2 часа.

Ночной срез пересобирает всё. Между срезами этот скрипт заново читает в ClinicalTrials.gov
только исследования подписанных молекул и сравнивает их запись с прошлой проверкой:
статус, опубликованные результаты, фазу, набор, дату обновления записи. Любое изменение
становится оповещением сразу, без ожидания утра. Первая проверка только запоминает записи.

    python scripts/watch_check.py
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.radar import snapshot, watch  # noqa: E402
from app.radar.events import interpret_stop  # noqa: E402
from app.radar.sources import ctgov  # noqa: E402

STATUS_RU = {
    "RECRUITING": "идёт набор",
    "NOT_YET_RECRUITING": "набор не начат",
    "ACTIVE_NOT_RECRUITING": "набор закрыт, исследование идёт",
    "ENROLLING_BY_INVITATION": "набор по приглашению",
    "COMPLETED": "завершено",
    "TERMINATED": "прекращено",
    "SUSPENDED": "приостановлено",
    "WITHDRAWN": "отозвано",
    "UNKNOWN": "статус неизвестен",
}
STOP = {"TERMINATED", "SUSPENDED", "WITHDRAWN"}


def latest_snapshot() -> dict | None:
    """Самый свежий срез по имени файла: конец периода, затем номер версии."""
    best, key = None, None
    for p in snapshot.DEFAULT_OUT.glob("radar_*.json"):
        m = re.match(r"radar_\d{4}-\d\d-\d\d_(\d{4}-\d\d-\d\d)(?:_r(\d+))?\.json$", p.name)
        if m and (key is None or (m[1], int(m[2] or 1)) > key):
            best, key = p, (m[1], int(m[2] or 1))
    return json.loads(best.read_text(encoding="utf-8")) if best else None


def state_of(record: dict) -> dict:
    ps = record.get("protocolSection") or {}
    st = ps.get("statusModule") or {}
    design = ps.get("designModule") or {}
    return {
        "status": st.get("overallStatus"),
        "why_stopped": st.get("whyStopped"),
        "results": bool(record.get("hasResults")),
        "phases": design.get("phases") or [],
        "enrollment": (design.get("enrollmentInfo") or {}).get("count"),
        "updated": (st.get("lastUpdatePostDateStruct") or {}).get("date"),
    }


def diff(nct: str, old: dict, new: dict) -> tuple[str, str, str] | None:
    """(важность, заголовок, текст) или None, если запись не менялась."""
    if old == new:
        return None
    if new["results"] and not old["results"]:
        return (
            "high",
            "Опубликованы результаты исследования",
            f"{nct}: результаты появились в реестре.",
        )
    if new["status"] != old["status"]:
        was, now = (
            STATUS_RU.get(old["status"], old["status"]),
            STATUS_RU.get(new["status"], new["status"]),
        )
        sev = "high" if new["status"] in STOP or new["status"] == "COMPLETED" else "medium"
        why = (
            f" Причина: «{new['why_stopped']}»."
            if new["status"] in STOP and new.get("why_stopped")
            else ""
        )
        title = f"Статус исследования: {now}"
        if new["status"] in STOP:
            st = interpret_stop(new.get("why_stopped"))
            if st["primary"] in ("business", "sponsor_decision") or "business" in st["labels"]:
                title = f"Финансовый сигнал: исследование {now} по деловой причине"
        return sev, title, f"{nct}: было «{was}», стало «{now}».{why}"
    parts = []
    if new["phases"] != old["phases"]:
        parts.append(
            f"фаза {', '.join(old['phases']) or 'нет'} → {', '.join(new['phases']) or 'нет'}"
        )
    if new["enrollment"] != old["enrollment"]:
        parts.append(f"набор {old['enrollment']} → {new['enrollment']}")
    if not parts:
        parts.append("запись обновлена в реестре")
    return "low", "Обновлена запись исследования", f"{nct}: {'; '.join(parts)}."


def main() -> int:
    subs = watch.subscriptions()
    if not subs:
        print("подписок нет")
        return 0
    snap = latest_snapshot()
    if not snap:
        print("срезов нет")
        return 0
    trials: dict[str, str] = {}
    for s in subs:
        c = snap["candidates"].get(s["id"])
        for nct in (c or {}).get("trial_ids") or []:
            if str(nct).upper().startswith("NCT"):
                trials.setdefault(nct.upper(), s["id"])
    known = watch._read("trials_state.json", {})
    mode = watch.modes()
    day = date.today().isoformat()
    fresh, alerts = {}, []
    ids = sorted(trials)
    for i in range(0, len(ids), 100):
        for item in ctgov.fetch_by_ids(ids[i : i + 100], None):
            rec = item["record"]
            nct = ((rec.get("protocolSection") or {}).get("identificationModule") or {}).get(
                "nctId"
            )
            if not nct:
                continue
            new = state_of(rec)
            fresh[nct] = new
            old = known.get(nct)
            ch = diff(nct, old, new) if old else None
            if not ch:
                continue
            sev, title, text = ch
            cid = trials[nct]
            if sev == "low" and mode.get(cid, "all") != "all":
                continue
            c = snap["candidates"][cid]
            alerts.append(
                {
                    "date": day,
                    "molecule_id": cid,
                    "name": c["name"],
                    "priority_before": c["score"].get("priority"),
                    "priority_after": c["score"].get("priority"),
                    "id": f"{day}:{cid}:{nct}:{new.get('updated')}:{new.get('status')}",
                    "kind": "finance" if title.startswith("Финансовый") else "registry",
                    "severity": sev,
                    "title": title,
                    "text": text + " Оценка пересчитается в утреннем срезе.",
                    "url": ctgov.study_url(nct),
                }
            )
    watch._write("trials_state.json", {**known, **fresh})
    watch.save_alerts(alerts)
    watch.notify(alerts)
    print(f"исследований проверено {len(fresh)} из {len(ids)}, оповещений {len(alerts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
