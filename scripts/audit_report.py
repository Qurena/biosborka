"""Отчёт «до → после» по аудиту Андрея: пять прежних лидеров B и пятёрка нового выпуска.

    python scripts/audit_report.py <B_до_исправлений.json> <B_r2.json> [трекер.xlsx]

Пишет docs/team/audit_p0_leaders.json; с трекером дополнительно заполняет листы
«Лидеры до исправлений», «Пятёрка после пересчёта», статусы задач и лист вопросов.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api.radar import _decisive_event, _eligible  # noqa: E402

OLD_LEADERS = ["pociredir", "QA102", "bezuclastinib", "pimicotinib", "pritelivir"]
WHY = {
    "pociredir": "Причина остановки «Sponsor Decision» больше не считается деловой, права 0,8 "
    "сняты (остановка права не подтверждает). Добавлено сообщение Fulcrum от 01.06.2026 о "
    "риске класса PRC2 по позиции FDA. Маршрут «наблюдение», статус «Требует проверки».",
    "QA102": "Размещение результатов больше не повышает клинику. Первичная точка NCT05536752 "
    "не достигла значимости (сообщение спонсора, n 32/37/39): клиника 0,7 → 0,5, маршрут "
    "«наблюдение» до ответа клинициста. Денег BMS в расчёте нет.",
    "bezuclastinib": "Совет прежний (одобрение FDA, малая молекула). Опустился из-за того, "
    "что выше поднялись кандидаты с подтверждённым механизмом без конкурентов (ChEMBL). "
    "Текст больше не утверждает, что ГРЛС проверен.",
    "pimicotinib": "Как bezuclastinib: совет прежний, место ниже, ГРЛС помечен как не проверенный.",
    "pritelivir": "Совет прежний. Выпуск и каталог теперь используют одно правило отбора, "
    "поэтому pritelivir виден и в каталоге (раньше был только в выпуске).",
}


def ranks(s):
    r = sorted(
        (c for c in s["candidates"].values() if _eligible(c)),
        key=lambda c: (-c["score"]["priority"], c["id"]),
    )
    return {c["id"]: i + 1 for i, c in enumerate(r)}


def main() -> int:
    old = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    new = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    ro, rn = ranks(old), ranks(new)
    version = Path(sys.argv[2]).name
    leaders = []
    for i, cid in enumerate(OLD_LEADERS, 1):
        o, n = old["candidates"][cid], new["candidates"].get(cid)
        sc = n["score"]
        leaders.append(
            {
                "place_before": i,
                "id": cid,
                "action_before": o["score"]["action"],
                "priority_before": o["score"]["priority"],
                "place_after": rn.get(cid),
                "in_release": cid in new["release"],
                "action_after": sc["action"],
                "priority_after": sc["priority"],
                "status": sc.get("status"),
                "next_action": sc.get("next_action"),
                "why": WHY[cid],
            }
        )
    top = []
    for i, cid in enumerate(new["release"], 1):
        c = new["candidates"][cid]
        ev = _decisive_event(c, new) or {}
        top.append(
            {
                "place": i,
                "id": cid,
                "action": c["score"]["action"],
                "priority": c["score"]["priority"],
                "status": c["score"].get("status"),
                "source": ev.get("url"),
                "event": f"{ev.get('label')} {ev.get('date')}",
                "next_action": c["score"].get("next_action"),
                "reason": c["score"]["main_reason"],
                "was_place": ro.get(cid),
            }
        )
    out = {
        "version": version,
        "method": new.get("method"),
        "leaders_before": leaders,
        "release_after": top,
        "counts": new["counts"],
    }
    (ROOT / "docs" / "team" / "audit_p0_leaders.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    if len(sys.argv) > 3:
        fill_tracker(Path(sys.argv[3]), out)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:3000])
    return 0


QUESTIONS = [
    (
        "pociredir",
        "клиницист",
        "Переносится ли риск класса PRC2, который назвало FDA, на "
        "применение pociredir в России, и есть ли путь к регистрации?",
        "все маршруты",
        "R02, W01",
    ),
    (
        "pociredir",
        "бизнес",
        "Готов ли правообладатель (Fulcrum, стратегический обзор) обсуждать права на Россию?",
        "лицензирование",
        "R02, R09",
    ),
    (
        "QA102",
        "клиницист",
        "Достаточно ли сигналов по вторичным показателям (скорость роста "
        "друз, площадь атрофии) для III фазы при недостигнутой первичной точке?",
        "все маршруты",
        "R02, W01",
    ),
    (
        "QA102",
        "клиницист",
        "Какая группа пациентов с промежуточной сухой ВМД в России и что им назначают сейчас?",
        "все маршруты",
        "R04, R09",
    ),
    (
        "BMS-986365",
        "клиницист",
        "Сколько новых входов в линию мКРРПЖ после одного ARPI в год "
        "в России (IN01) и какая длительность терапии (IN04)?",
        "лицензирование",
        "R03, R09",
    ),
    (
        "BMS-986365",
        "клиницист",
        "Подтвердите популяцию, линию и компаратор досье: rechARge "
        "против выбора врача (доцетаксел, абиратерон, энзалутамид).",
        "все маршруты",
        "R04",
    ),
    (
        "BMS-986365",
        "бизнес",
        "Источник или подписанное допущение для цены упаковки, фасовки "
        "и доли доступа (IN02, IN10, IN11).",
        "лицензирование",
        "R03",
    ),
    (
        "bezuclastinib, pimicotinib, pritelivir",
        "бизнес",
        "Проверить ГРЛС и патенты РФ/ЕАПВ: зарегистрированы ли вещества или аналоги в России?",
        "производство",
        "R08, R09",
    ),
    (
        "afimetoran, bomedemstat, foscenvivint",
        "юрист",
        "Патентная чистота в России и ЕАПВ "
        "до собственной разработки (ключ Роспатента ещё не установлен на сервере).",
        "разработка",
        "R09",
    ),
    (
        "telaglenastat",
        "клиницист",
        "Причина остановки NCT04824937 «Calithera pulled out»: "
        "есть ли клинический или регуляторный риск и кто сейчас владеет правами?",
        "все маршруты",
        "R02",
    ),
]
STATUS = {
    "R01": "Исправлено",
    "R02": "Исправлено",
    "R03": "Исправлено",
    "R04": "Исправлено",
    "R05": "Исправлено",
    "R06": "Частично",
    "R07": "Частично",
    "R08": "Частично",
    "R09": "Частично",
    "R10": "Частично",
    "R11": "Частично",
    "R12": "Не начато",
    "W01": "Принято локально",
    "W02": "Принято локально",
    "W03": "Принято локально",
    "W04": "Принято локально",
    "W05": "Частично",
    "W06": "Частично",
    "W07": "Частично",
    "W08": "Частично",
}


def fill_tracker(path: Path, data: dict) -> None:
    import openpyxl

    wb = openpyxl.load_workbook(path)
    ws = wb["Лидеры до исправлений"]
    for row in ws.iter_rows(min_row=4):
        cid = row[1].value
        x = next((r for r in data["leaders_before"] if r["id"] == cid), None)
        if not x:
            continue
        row[4].value = x["place_after"]
        row[5].value = x["action_after"]
        row[6].value = x["priority_after"]
        row[7].value = x["why"]
        row[9].value = "tests/radar/test_audit_p0.py; досье в версии " + data["version"]
        row[11].value = "Ожидает проверки экспертом"
        row[12].value = data["version"]
    ws = wb["Пятёрка после пересчёта"]
    rows = [r for r in ws.iter_rows(min_row=4) if isinstance(r[0].value, int)]
    for row, x in zip(rows, data["release_after"], strict=False):
        row[1].value = x["id"]
        row[2].value = x["action"]
        row[3].value = x["priority"]
        row[4].value = x["source"]
        row[6].value = x["status"]
        row[7].value = data["version"]
        row[8].value = f"{x['event']}. {x['reason']} Дальше: {x['next_action']}"
    ws = wb["Задачи"]
    for row in ws.iter_rows(min_row=5):
        if row[0].value in STATUS:
            row[4].value = STATUS[row[0].value]
            row[6].value = "Миша"
            row[7].value = data["version"]
    qs = wb.create_sheet("Вопросы клиницисту и бизнесу")
    qs.append(["Кандидат", "Кому", "Вопрос", "От ответа зависит", "Задача", "Статус"])
    for q in QUESTIONS:
        qs.append([*q, "Ожидает ответа"])
    for col, w in zip("ABCDEF", (26, 12, 90, 18, 12, 16), strict=True):
        qs.column_dimensions[col].width = w
    out = path.with_name(path.stem + "_Misha.xlsx")
    wb.save(out)
    print("трекер:", out)


if __name__ == "__main__":
    raise SystemExit(main())
