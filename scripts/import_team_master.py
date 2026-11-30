"""Импорт рабочей книги команды (Izvarino_Master_vXX.xlsx, автор — Андрей) в JSON радара.

    python scripts/import_team_master.py <Izvarino_Master_v07.xlsx>

Текст ячеек переносится дословно, с источниками из книги, без пересказа. Результат —
radar_inputs/curated/team_master.json: досье BMS-986365 и MariTide, вводы IN01–IN11,
реальные упаковки препаратов сравнения, матрица приёмки, контрольные профили шкалы,
вопросы клиницисту. Радар прикрепляет досье к кандидату по алиасам.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, datetime
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parents[1] / "radar_inputs" / "curated" / "team_master.json"

ALIASES = {
    "bms-986365": ["BMS-986365", "CC-94676", "dezandrodeg"],
    "maritide": ["MariTide", "AMG 133", "AMG-133", "maridebart cafraglutide"],
}
TRACKED_NCT = {
    "bms-986365": ["NCT04428788", "NCT06764485"],
    "maritide": ["NCT04478708", "NCT05669599", "NCT06858839"],
}


def _v(x):
    if x is None:
        return ""
    if isinstance(x, (datetime, date)):
        return x.strftime("%Y-%m-%d")
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x).strip()


def _rows(ws):
    for row in ws.iter_rows(values_only=True):
        vals = [_v(x) for x in row]
        while vals and not vals[-1]:
            vals.pop()
        if vals:
            yield vals


def _after_header(ws, first: str, keys: list[str], stop_on_short: bool = False):
    out, started = [], False
    title = []
    for vals in _rows(ws):
        if not started:
            if vals[0] == first:
                started = True
            else:
                title.append(vals[0])
            continue
        if stop_on_short and len(vals) < 2:
            break
        out.append({k: (vals[i] if i < len(vals) else "") for i, k in enumerate(keys)})
    return title, out


def convert(path: Path) -> dict:
    wb = openpyxl.load_workbook(path, data_only=True)
    t_bms, bms = _after_header(
        wb["Досье BMS · решение"], "Шаг", ["step", "established", "source", "decision"]
    )
    t_mt, mt = _after_header(
        wb["Досье MariTide"], "Вопрос", ["question", "data", "implication", "check"]
    )
    _, inputs = _after_header(
        wb["Вводы BMS"],
        "Код",
        [
            "code",
            "parameter",
            "example",
            "rf_value",
            "active",
            "unit",
            "basis",
            "example_date",
            "rf_source",
            "rf_date",
            "rf_availability",
            "basis_type",
        ],
        stop_on_short=True,
    )
    inputs = [r for r in inputs if r["code"].startswith("IN")]
    packs = []
    started = False
    for vals in _rows(wb["Вводы BMS"]):
        if vals[0] == "Препарат":
            started = True
            continue
        if started:
            if len(vals) < 9:
                break
            packs.append(
                dict(
                    zip(
                        [
                            "drug",
                            "context",
                            "daily_mg",
                            "mg_per_unit",
                            "units_per_pack",
                            "units_per_day",
                            "days_per_pack",
                            "date",
                            "source",
                            "checked_at",
                            "limits",
                        ],
                        vals,
                        strict=False,
                    )
                )
            )
    _, acceptance = _after_header(
        wb["Приёмка кейса"],
        "ID",
        ["id", "requirement", "basis", "status", "evidence", "acceptance"],
    )
    _, cusdev = _after_header(
        wb["Касдев с клиницистом"], "Время", ["time", "topic", "ask", "probe", "record", "why"]
    )
    _, center = _after_header(
        wb["Что попросить у центра"], "Запросить", ["ask", "unit", "form", "check", "target"]
    )
    _, threshold = _after_header(
        wb["Порог сделки"],
        "Показатель",
        ["indicator", "selected", "alternative", "driver"],
        stop_on_short=True,
    )
    return {
        "source": {
            "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "author": "Андрей Деев (команда 49А)",
            "imported_at": date.today().isoformat(),
        },
        "dossiers": {
            "bms-986365": {
                "title": t_bms[0] if t_bms else "BMS-986365",
                "subtitle": t_bms[1] if len(t_bms) > 1 else "",
                "aliases": ALIASES["bms-986365"],
                "tracked_nct": TRACKED_NCT["bms-986365"],
                "kind": "candidate",
                "steps": bms,
                "scale": {
                    "clinical": {
                        "lo": 1,
                        "hi": 2,
                        "basis": "manual",
                        "why": "Одногрупповые данные I фазы: PSA50 "
                        "19/60 (32%), rPFS 6,3 мес; принят "
                        "только клинический интервал 1–2",
                    }
                },
                "action": "Наблюдать; проверить когорту РФ и объём прав",
            },
            "maritide": {
                "title": t_mt[0] if t_mt else "MariTide",
                "subtitle": t_mt[1] if len(t_mt) > 1 else "",
                "aliases": ALIASES["maritide"],
                "tracked_nct": TRACKED_NCT["maritide"],
                "kind": "portfolio_threat",
                "threatened_product": "Листата (орлистат)",
                "rows": mt,
                "action": "Наблюдать как угрозу портфелю: III фаза, регистрация, "
                "цена и поставки в РФ",
            },
        },
        "demand_inputs_bms": inputs,
        "comparator_packs": packs,
        "deal_threshold": threshold,
        "acceptance": acceptance,
        "cusdev": cusdev,
        "center_requests": center,
    }


def main(argv):
    data = convert(Path(argv[1]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    d = data["dossiers"]
    print(
        f"BMS шагов: {len(d['bms-986365']['steps'])}, "
        f"MariTide строк: {len(d['maritide']['rows'])}"
        f", вводов: {len(data['demand_inputs_bms'])}, упаковок: {len(data['comparator_packs'])}"
        f", приёмка: {len(data['acceptance'])}"
    )


if __name__ == "__main__":
    main(sys.argv)
