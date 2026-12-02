"""Дополнить срез типом молекулы из ChEMBL для кандидатов, у которых тип неизвестен.

Тип молекулы задаёт направление «Исполнение»: малую молекулу компания синтезирует сама,
для антител и клеточных продуктов нужен партнёр. Совпадение принимается только по точному
названию или коду (chembl.find_molecule), догадок по похожим строкам нет. Оценка
пересчитывается, новая версия среза сохраняется рядом.

    python scripts/add_chembl_types.py snapshots/<срез>.json
        [--previous snapshots/<предыдущий>.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from rebuild_snapshots import rescore  # noqa: E402

from app.radar.snapshot import ENRICH_CACHE  # noqa: E402
from app.radar.sources import chembl  # noqa: E402


def lookup(c: dict) -> dict | None:
    m = chembl.find_molecule(c["aliases"] or [c["name"]], ENRICH_CACHE)
    if not m:
        return None
    cid = m["molecule_chembl_id"]
    return {
        "id": cid,
        "url": chembl.PAGE + cid,
        "name": m.get("pref_name"),
        "type": m.get("molecule_type"),
        "modality": chembl.MOLECULE_TYPES.get(m.get("molecule_type") or ""),
        "max_phase": chembl.phase(m),
        "first_approval": m.get("first_approval"),
        "matched": m.get("_matched"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("--previous", type=Path, default=None)
    a = ap.parse_args()
    snap = json.loads(a.snapshot.read_text(encoding="utf-8"))
    enr_all = snap.setdefault("enrichment", {})
    todo = [
        c
        for c in snap["candidates"].values()
        if c.get("eligible", True)
        and c.get("modality") == "unknown"
        and not (enr_all.get(c["id"]) or {}).get("chembl")
    ]
    stats = {"checked": 0, "found": 0, "typed": 0, "errors": 0}
    for c in todo:
        stats["checked"] += 1
        try:
            found = lookup(c)
        except Exception:  # источник недоступен: тип остаётся неизвестным, это видно в отчёте
            stats["errors"] += 1
            continue
        if not found:
            continue
        stats["found"] += 1
        stats["typed"] += bool(found["modality"])
        enr_all.setdefault(c["id"], {"sources": [], "errors": []})["chembl"] = found
    snap["sources"].setdefault("enrichment", {})["chembl_types"] = stats
    out = rescore(a.snapshot, a.previous, source=snap)
    print(f"ChEMBL: {stats}, срез {out.name if out else a.snapshot.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
