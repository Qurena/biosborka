"""Влить проверенные российские данные по молекулам в ручной контекст радара.

Файл команды (JSON) содержит по каждой молекуле когорту, лечение в России, патенты,
проверку ГРЛС, записи с источниками (rf_evidence), открытые вопросы (rf_gaps) и вывод
проверки (rf_review). Данные попадают в radar_inputs/rf_context.json и закрепляются
в каждом новом срезе, поэтому ежедневное обновление их не стирает.

    python scripts/import_ru_data.py путь/к/файлу.json [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "radar_inputs" / "rf_context.json"

# поля, которые принимаем из файла команды; остальное игнорируем, чтобы не тащить мусор
FIELDS = {
    "cohort",
    "cohort_source",
    "comparator_rf",
    "comparator_source",
    "patents",
    "patents_source",
    "patent_documents",
    "route_blocks",
    "grls_checked",
    "grls_registered",
    "grls_url",
    "grls_summary",
    "rf_evidence",
    "rf_gaps",
    "rf_review",
    "verified_on",
}


def merge(target: dict, incoming: dict) -> tuple[dict, list[str]]:
    meta = incoming.get("_verified_release") or {}
    note = (
        f"Российские данные команды, версия {meta.get('version', 'без номера')}, "
        f"проверены {meta.get('checked_at', 'без даты')}"
    )
    changed = []
    for key, val in incoming.items():
        if key.startswith("_") or not isinstance(val, dict):
            continue
        entry = dict(target.get(key) or {})
        entry.update({k: v for k, v in val.items() if k in FIELDS})
        entry["_source_note"] = note
        target[key] = entry
        changed.append(key)
    return target, changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    incoming = json.loads(a.source.read_text(encoding="utf-8"))
    target = json.loads(TARGET.read_text(encoding="utf-8")) if TARGET.exists() else {}
    target, changed = merge(target, incoming)
    if not a.dry_run:
        TARGET.write_text(json.dumps(target, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"молекул обновлено: {len(changed)}: {', '.join(changed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
