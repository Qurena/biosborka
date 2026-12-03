"""Ежедневное обновление без ручных срезов: запускается таймером на сервере в 06:00 МСК.

1. Собирает срез за последние 60 дней по реестрам (CT.gov, FDA) с обогащением.
2. Переносит уже собранные данные по молекулам из вчерашнего среза (российские реестры,
   Роспатент, дополнительные открытые базы), чтобы досье не теряли их, и пересчитывает оценку.
3. Сравнивает со вчерашним срезом: оповещения по подпискам и утренний дайджест.
4. Обновляет ленту изменений патентного права.
5. Хранит 7 последних ежедневных срезов, остальные ежедневные удаляет.

    python scripts/daily_update.py [--days 60] [--offline]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from add_ru_sources import ru_entry  # noqa: E402
from rebuild_snapshots import rescore  # noqa: E402

from app.radar import snapshot, watch  # noqa: E402
from app.radar.sources import patent_law, ru_pharma  # noqa: E402

DAILY_LABEL = "Ежедневный срез"
KEEP_DAILY = 7
CARRY = ("ru", "extra", "rospatent", "chembl")


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def daily_snapshots(out: Path) -> list[Path]:
    files = []
    for p in out.glob("radar_*.json"):
        try:
            with p.open(encoding="utf-8") as f:
                head = f.read(4000)
        except OSError:
            continue
        if f'"label": "{DAILY_LABEL}' in head:
            files.append(p)
    return sorted(files, key=lambda p: p.stat().st_mtime)


def latest_any(out: Path) -> Path | None:
    """Самый свежий срез: позже конец периода, старше версия, позже запуск."""
    best, key = None, None
    for p in out.glob("radar_*.json"):
        try:
            s = _load(p)
        except (OSError, ValueError):
            continue
        k = (
            s["period"]["to"],
            int((s.get("version") or "r1").lstrip("r") or 1),
            s.get("run_at", ""),
        )
        if key is None or k > key:
            best, key = p, k
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--offline", action="store_true", help="только сохранённые ответы, без сети")
    a = ap.parse_args()
    out = snapshot.DEFAULT_OUT
    today = date.today()
    prev_path = latest_any(out)
    print(f"предыдущий срез: {prev_path.name if prev_path else 'нет'}")

    raw = snapshot.run(
        today - timedelta(days=a.days - 1),
        today,
        out_dir=out,
        label=f"{DAILY_LABEL} {today.strftime('%d.%m.%Y')}",
        previous=prev_path,
        offline=a.offline,
    )
    cur = _load(raw)
    # перенос собранных данных из вчерашнего среза и пересчёт
    if prev_path:
        prev = _load(prev_path)
        enr = cur.setdefault("enrichment", {})
        moved = 0
        for cid, old in (prev.get("enrichment") or {}).items():
            if cid not in cur["candidates"]:
                continue
            slot = enr.setdefault(cid, {"sources": [], "errors": []})
            for k in CARRY:
                if old.get(k) and not slot.get(k):
                    slot[k] = old[k]
                    moved += 1
        print(f"перенесено полей обогащения: {moved}")
        # подписки и выпуск: российские данные заново, чтобы видеть новые клинические рекомендации
        try:
            recs = ru_pharma.clinrecs(None)
        except Exception as exc:
            recs = None
            print(f"клинические рекомендации недоступны: {type(exc).__name__}")
        if recs:
            stats: dict = {}
            subs = {s["id"] for s in watch.subscriptions()}
            ids = [*subs, *(cur.get("release") or [])]
            for cid in dict.fromkeys(i for i in ids if i in cur["candidates"]):
                slot = enr.setdefault(cid, {"sources": [], "errors": []})
                # подписки: реестр цен заново, без кэша; остальные читают сохранённый ответ
                cache = None if cid in subs else snapshot.ENRICH_CACHE
                slot["ru"] = ru_entry(cur["candidates"][cid], recs, cache, stats)
            print(f"российские данные обновлены: {stats}")
        final = rescore(raw, prev_path, source=cur)
        raw.unlink(missing_ok=True)
        cur = _load(final)
        # промежуточный файл удалён, ссылка на него в срезе не нужна
        if cur.pop("derived_from", None):
            snapshot.write_atomic_replace(final, cur)
    else:
        final, prev = raw, None
    cur["id"] = final.name

    day = today.isoformat()
    # патентное право
    try:
        items = patent_law.pravo_acts() + patent_law.news()
    except Exception as exc:  # лента не должна останавливать обновление
        print(f"патентное право недоступно: {type(exc).__name__}")
        items = []
    _, fresh_law = watch.merge_patent_law(items, day)
    print(f"патентное право: всего {len(items)}, новых {len(fresh_law)}")

    if prev:
        prev["id"] = prev_path.name
        ids = [s["id"] for s in watch.subscriptions()]
        new_alerts = watch.compute_alerts(prev, cur, ids, day, watch.modes())
        watch.save_alerts(new_alerts)
        watch.notify(new_alerts)
        watch.save_digest(watch.build_digest(prev, cur, day, new_alerts, fresh_law))
        print(f"оповещений по подпискам: {len(new_alerts)}")

    daily = daily_snapshots(out)
    for old in daily[:-KEEP_DAILY]:
        old.unlink(missing_ok=True)
        print(f"удалён старый ежедневный срез {old.name}")
    print(f"готово: {final.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
