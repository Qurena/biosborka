"""Дополнить готовый срез патентами России и ЕАПВ (Роспатент) и пересчитать оценку.

    ROSPATENT_API_KEY=... python scripts/add_rospatent.py snapshots/<срез>.json [--top 40]
        [--previous snapshots/<предыдущий>.json]

Ищем по выпуску, наблюдению команды и верху рейтинга. Ответы кэшируются в data/enrich_cache
без ключа. Срез перезаписывается атомарно; метод и события не меняются.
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
from app.radar.sources import rospatent  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--previous", type=Path, default=None)
    a = ap.parse_args()
    if not rospatent.api_key():
        print("ROSPATENT_API_KEY не задан")
        return 2
    snap = json.loads(a.snapshot.read_text(encoding="utf-8"))
    cands = snap["candidates"]
    ranked = sorted(
        (c for c in cands.values() if c.get("eligible", True)),
        key=lambda c: -c["score"]["priority"],
    )[: a.top]
    ids = list(
        dict.fromkeys(
            snap["release"] + list(snap.get("watchlist", {}).values()) + [c["id"] for c in ranked]
        )
    )
    enr = snap.setdefault("enrichment", {})
    found = errors = 0
    for cid in ids:
        c = cands[cid]
        names = [c["name"], *[x for x in c["aliases"] if x != c["name"]]][:5]
        try:
            rp = rospatent.search(names, ENRICH_CACHE)
        except Exception as exc:  # лимит или сбой — видно в отчёте среза
            errors += 1
            print(f"{cid}: {type(exc).__name__}")
            continue
        if rp is None:
            continue
        enr.setdefault(cid, {"sources": [], "errors": []})["rospatent"] = rp
        found += bool(rp["n_ru_ea"])
    stats = snap["sources"].setdefault("enrichment", {})
    stats["rospatent"] = {"checked": len(ids) - errors, "with_ru_ea": found, "errors": errors}
    a.snapshot.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    rescore(a.snapshot, a.previous)
    print(
        f"Роспатент: проверено {len(ids) - errors}, с документами РФ/ЕАПВ {found}, ошибок {errors}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
