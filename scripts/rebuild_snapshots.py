"""Пересборка срезов A и B исправленным методом из тех же сохранённых ответов реестров.

    python scripts/rebuild_snapshots.py [--version r3] [--online]
    python scripts/rebuild_snapshots.py --rescore --version r2

Режим по умолчанию — повтор без сети. Ответы реестров, первичные точки и обогащение
читаются из локального кэша. Отсутствие основных данных прерывает сборку; пробелы во
вторичных источниках отмечаются в срезе. Прежние файлы сохраняются. При --rescore параметр --version
выбирает исходный срез, а результат получает следующий свободный номер.
"""

from __future__ import annotations

import argparse
import json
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


def rescore(path: Path, previous: Path | None, *, source: dict | None = None) -> Path:
    """Пересчитать сохранённые события под новым идентификатором."""
    old = source if source is not None else json.loads(path.read_text(encoding="utf-8"))
    events = [snapshot.event_from_dict(e) for e in old["events"].values()]
    stored = old.get("enrichment") or {}
    stats = old["sources"]

    def enricher(cands, scores, always, events_by_id):
        return {k: v for k, v in stored.items()}, stats.get("enrichment", {})

    p = old["period"]
    label = old["label"].removesuffix(f" · {old.get('version', 'r1')}")
    snap = snapshot.build_snapshot(
        events,
        {k: v for k, v in stats.items() if k != "enrichment"},
        date.fromisoformat(p["from"]),
        date.fromisoformat(p["to"]),
        label,
        snapshot.utc_now_iso(),
        rf_context=snapshot.load_rf_context(),
        enricher=enricher,
        as_known=(old.get("mode") or {}).get("kind") == "as_known",
    )
    snap["derived_from"] = path.name
    if previous is None and old.get("previous"):
        archived_previous = path.with_name(old["previous"])
        if archived_previous.is_file():
            previous = archived_previous
    if previous:
        prev = json.loads(previous.read_text(encoding="utf-8"))
        snap["previous"] = previous.name
        snap["changes"] = snapshot.diff(prev, snap)
    out = snapshot.publish_snapshot(snap, path.parent, new_revision=True)
    print(f"{path.name} → {out.name}: выпуск {snap['release']}")
    return out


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
    for key, start, end, _ in PERIODS:
        path = snapshot.snapshot_path(snapshot.DEFAULT_OUT, start, end, args.version)
        if not args.rescore and (not args.only or key == args.only) and path.exists():
            ap.error(f"Версия уже существует: {path.name}. Выберите новое значение --version.")
    prev = None
    for key, start, end, label in PERIODS:
        path = snapshot.snapshot_path(snapshot.DEFAULT_OUT, start, end, args.version)
        if args.only and key != args.only:
            prev = path
            continue
        if args.rescore:
            out = rescore(path, prev)
        else:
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
