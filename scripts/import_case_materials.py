"""Импорт материалов организаторов (Яндекс.Диск из QR последнего слайда кейса) в JSON.

    python scripts/import_case_materials.py <Prostate_Cancer_Trial_Registry.xlsx>

Пишет app/radar/reference/case_prostate/*.json. Значения переносятся как есть (текстом),
статусы извлечения (AVAILABLE, NOT_EXTRACTED, …) сохраняются — «не извлечено» ≠ «нет эффекта».
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parents[1] / "app" / "radar" / "reference" / "case_prostate"
SOURCE_URL = "https://disk.yandex.ru/d/NH6u6Gr4hYk0FQ"

TRIAL_KEYS = [
    "id",
    "name",
    "publications",
    "phase",
    "disease_state",
    "population",
    "n",
    "experimental",
    "control",
    "progression_endpoint",
    "progression_result",
    "os",
    "orr",
    "pr_rate",
    "safety",
    "context",
    "sources",
    "checked_at",
    "status_pfs",
    "status_os",
    "status_orr",
    "status_pr",
    "status_safety",
]


def _rows(ws):
    for row in ws.iter_rows(values_only=True):
        vals = ["" if v is None else str(v).strip() for v in row]
        if any(vals):
            yield vals


def _table(ws, header_first: str, keys: list[str]) -> list[dict]:
    out, started = [], False
    for vals in _rows(ws):
        if not started:
            started = vals[0] == header_first
            continue
        if not vals[0]:
            continue
        out.append({k: (vals[i] if i < len(vals) else "") for i, k in enumerate(keys)})
    return out


def convert(xlsx: Path) -> dict[str, list]:
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    trials = _table(wb["Исследования"], "ID", TRIAL_KEYS)
    for t in trials:
        t["n"] = int(float(t["n"])) if t["n"] else None
        t["sources"] = t["sources"].split()
    drugs = _table(wb["Препараты"], "МНН", ["inn", "trials", "trial_ids", "role", "rf_context"])
    for d in drugs:
        d["trial_ids"] = [x.strip() for x in d["trial_ids"].split(";") if x.strip()]
    reg = _table(
        wb["Регистрация РФ"],
        "МНН или режим",
        ["inn", "product", "indication", "check_level", "grls_status", "sources", "checked_at"],
    )
    criteria = _table(wb["Критерии"], "Код", ["code", "name", "definition", "context", "source"])
    rf = []
    for vals in _rows(wb["РФ 2024"]):
        if len(vals) >= 5 and vals[1] and vals[0] not in ("Показатель",):
            try:
                value = float(vals[1].replace(",", "."))
            except ValueError:
                continue
            rf.append(
                {
                    "indicator": vals[0],
                    "value": value,
                    "unit": vals[2],
                    "page": vals[3],
                    "source": vals[4],
                    "citation": "Каприн, Старинский, Шахзадова. Состояние онкологической "
                    "помощи населению России в 2024 году, табл. 51",
                }
            )
    meta = {
        "source_url": SOURCE_URL,
        "file": xlsx.name,
        "sha256": hashlib.sha256(xlsx.read_bytes()).hexdigest(),
        "note": "Справочник организаторов, версия 21.11.2026. Результаты сравниваются внутри "
        "КИ; разные популяции и конечные точки нельзя ранжировать напрямую.",
    }
    return {
        "trials": trials,
        "drugs": drugs,
        "rf_registration": reg,
        "criteria": criteria,
        "rf_2024": rf,
        "meta": [meta],
    }


def main(argv: list[str]) -> None:
    data = convert(Path(argv[1]))
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in data.items():
        (OUT / f"{name}.json").write_text(
            json.dumps(rows if name != "meta" else rows[0], ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(f"{name}: {len(rows)}")


if __name__ == "__main__":
    main(sys.argv)
