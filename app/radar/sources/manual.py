"""Курируемые события из источников без открытого API или с запретом автоматической
выгрузки: jRCT/JPRN, PMDA/MHLW, CDE/NMPA/ChiCTR, пресс-релизы спонсоров, отказы FDA (CRL).

Формат файла (JSON-список), каждая запись обязана иметь URL первоисточника:
{"id": "...",
 "type": "approval|submission|rejection|new_indication|results_posted|trial_stopped|...",
 "event_date": "2026-11-05", "published_at": "2026-11-06", "title": "...",
 "registry": "NMPA|PMDA|MHLW|CDE|jRCT|ChiCTR|press", "country": "CN|JP|US",
 "interventions": ["..."], "conditions": ["..."], "sponsor": "...", "phase": "Phase 2",
 "url": "https://...", "evidence_quote": "точная цитата из источника", "stop_reason": null,
 "checked_by": "кто сверил вручную"}
"""

from __future__ import annotations

import json
from pathlib import Path


def load_manual_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    for row in rows:
        missing = [k for k in ("id", "type", "title", "url", "interventions") if not row.get(k)]
        if missing:
            raise ValueError(f"Ручное событие {row.get('id')}: нет полей {missing}")
    return rows


def drafts(rows: list[dict]) -> list[str]:
    """Записи без цитаты или проверившего: черновики, в срез не идут (видно в отчёте)."""
    return [r["id"] for r in rows if not r.get("evidence_quote") or not r.get("checked_by")]
