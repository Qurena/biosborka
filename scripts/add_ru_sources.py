"""Дополнить срез российскими открытыми источниками: реестр предельных цен ЖНВЛП
(регистрация в России и цена упаковки) и клинические рекомендации Минздрава по коду МКБ.

Проверяются выпуск, наблюдаемые молекулы, верх списка по приоритету и молекулы с высоким
потолком. Запросы идут по одному с паузой и кэшируются. Оценка пересчитывается, новая
версия среза сохраняется рядом.

    python scripts/add_ru_sources.py snapshots/<срез>.json [--top 60]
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
from app.radar.sources import ru_pharma  # noqa: E402
from app.radar.sources.http import utc_now_iso  # noqa: E402
from app.radar.sources.rospatent import translit_inn  # noqa: E402


def pick(snap: dict, top: int) -> list[str]:
    cands = snap["candidates"]
    ok = [c for c in cands.values() if c.get("eligible", True)]
    by_prio = sorted(ok, key=lambda c: -c["score"]["priority"])[:top]
    high = [c for c in ok if (c["score"].get("scale") or {}).get("s_max", 0) >= 80]
    ids = snap["release"] + list((snap.get("watchlist") or {}).values())
    ids += [c["id"] for c in by_prio + high]
    return list(dict.fromkeys(i for i in ids if i in cands))


def ru_entry(c: dict, recs: list[dict], cache, stats: dict) -> dict:
    """Российские данные одной молекулы: реестр цен и клинические рекомендации по МКБ."""
    out: dict = {"checked_at": utc_now_iso()}
    try:
        ru_name = next(
            (translit_inn(n) for n in [c["name"], *c["aliases"]] if translit_inn(n)), None
        )
        if ru_name:
            out["price"] = ru_pharma.price_register(ru_name, cache)
            stats["registered_ru"] = stats.get("registered_ru", 0) + out["price"]["registered"]
        icd: list[str] = []
        for cond in (c.get("conditions") or [])[:2]:
            icd += [x for x in ru_pharma.disease_icd(cond, ENRICH_CACHE) if x not in icd]
        if icd:
            out["icd"] = icd
            out["guidelines"] = ru_pharma.guidelines_for(icd, recs)
            stats["with_icd"] = stats.get("with_icd", 0) + 1
            stats["with_guidelines"] = stats.get("with_guidelines", 0) + bool(out["guidelines"])
    except Exception as exc:  # источник недоступен: видно в отчёте, данные не выдумываем
        out["error"] = type(exc).__name__
        stats["errors"] = stats.get("errors", 0) + 1
    stats["checked"] = stats.get("checked", 0) + 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("--top", type=int, default=60)
    a = ap.parse_args()
    snap = json.loads(a.snapshot.read_text(encoding="utf-8"))
    recs = ru_pharma.clinrecs(ENRICH_CACHE)
    enr_all = snap.setdefault("enrichment", {})
    stats = {"checked": 0, "registered_ru": 0, "with_icd": 0, "with_guidelines": 0, "errors": 0}
    for cid in pick(snap, a.top):
        enr_all.setdefault(cid, {"sources": [], "errors": []})["ru"] = ru_entry(
            snap["candidates"][cid], recs, ENRICH_CACHE, stats
        )
    snap["sources"].setdefault("enrichment", {})["ru"] = stats
    out_path = rescore(a.snapshot, None, source=snap)
    print(f"Россия: {stats}, срез {out_path.name if out_path else a.snapshot.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
