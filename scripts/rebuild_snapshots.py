"""Пересборка срезов A и B исправленным методом из тех же сохранённых ответов реестров.

    python scripts/rebuild_snapshots.py [--version r2] [--online]

Режим по умолчанию — повтор (offline): CT.gov, openFDA и список отслеживания читаются только
из data/radar_cache; если ответа нет, сборка падает, а не идёт в сеть. Обогащение и первичные
точки берутся из своего кэша, недостающее догружается из открытых API. Прежние файлы срезов
не перезаписываются: новая версия получает суффикс (_r2).
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.radar import snapshot  # noqa: E402

PERIODS = [
    ("A", date(2026, 10, 1), date(2026, 10, 31), "Срез A, 01.10–31.10.2026"),
    ("B", date(2026, 10, 1), date(2026, 11, 28), "Срез B, 01.10–28.11.2026"),
]


def rescore(path: Path, previous: Path | None) -> None:
    """Пересчёт готового среза текущим методом: те же события, то же обогащение."""
    import json

    from app.radar.snapshot import (
        build_snapshot,
        diff,
        event_from_dict,
        load_rf_context,
        write_atomic,
    )

    old = json.loads(path.read_text(encoding="utf-8"))
    events = [event_from_dict(e) for e in old["events"].values()]
    stored = old.get("enrichment") or {}
    stats = old["sources"]

    def enricher(cands, scores, always, events_by_id):
        return {k: v for k, v in stored.items()}, stats.get("enrichment", {})

    p = old["period"]
    snap = build_snapshot(
        events,
        {k: v for k, v in stats.items() if k != "enrichment"},
        date.fromisoformat(p["from"]),
        date.fromisoformat(p["to"]),
        old["label"],
        old["run_at"],
        rf_context=load_rf_context(),
        enricher=enricher,
    )
    snap.update({k: old[k] for k in ("id", "version") if k in old})
    if previous:
        prev = json.loads(previous.read_text(encoding="utf-8"))
        snap["previous"] = previous.name
        snap["changes"] = diff(prev, snap)
    write_atomic(path, snap)
    print(f"пересчитан {path.name}: выпуск {snap['release']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="r2")
    ap.add_argument("--online", action="store_true", help="разрешить сеть для реестров")
    ap.add_argument("--only", choices=["A", "B"], default=None)
    ap.add_argument(
        "--rescore",
        action="store_true",
        help="пересчитать готовые срезы версии текущим методом (без сети)",
    )
    args = ap.parse_args()
    prev = None
    if args.rescore:
        for _key, start, end, _label in PERIODS:
            path = snapshot.snapshot_path(snapshot.DEFAULT_OUT, start, end, args.version)
            rescore(path, prev)
            prev = path
        return 0
    for key, start, end, label in PERIODS:
        path = snapshot.snapshot_path(snapshot.DEFAULT_OUT, start, end, args.version)
        if args.only and key != args.only:
            prev = path
            continue
        out = snapshot.run(
            start,
            end,
            label=f"{label}, версия {args.version}",
            previous=prev,
            version=args.version,
            offline=not args.online,
        )
        print(f"{key}: {out.name}")
        prev = out
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
