"""Дополнить срез открытыми источниками: CT.gov (мир и Россия), Open Targets, PubChem,
EMA, инструкции FDA и ссылки на российские реестры. Оценка пересчитывается, новая версия
сохраняется рядом.

    python scripts/add_extra_sources.py snapshots/<срез>.json [--top 40]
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
from app.radar.sources import extra, rospatent  # noqa: E402


def collect(c: dict, enr: dict, ema: dict | None) -> tuple[dict, list[str]]:
    names = [c["name"], *[a for a in c["aliases"] if a != c["name"]]]
    latin = [n for n in names if n.isascii()]
    out, errors = {}, []
    chembl = ((enr or {}).get("chembl") or {}).get("id")

    def step(key, fn):
        try:
            val = fn()
            if val:
                out[key] = val
        except Exception as exc:  # источник недоступен — видно в отчёте среза
            errors.append(f"{key}: {type(exc).__name__}")

    step("trials_world", lambda: extra.ctgov_landscape(c["name"], ENRICH_CACHE))
    step("opentargets", lambda: extra.opentargets(c["name"], ENRICH_CACHE, chembl))
    step("pubchem", lambda: extra.pubchem(c["name"], ENRICH_CACHE))
    step(
        "fda_label",
        lambda: (
            extra.fda_label(c["name"], ENRICH_CACHE)
            if c.get("max_phase") == "Registration"
            else None
        ),
    )
    if ema is not None:
        step("ema", lambda: extra.ema_lookup(ema, latin))
    ru = rospatent.translit_inn(c["name"]) if c["name"].isascii() else None
    out["russia"] = extra.russia_links(c["name"], ru)
    return out, errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--previous", type=Path, default=None)
    a = ap.parse_args()
    snap = json.loads(a.snapshot.read_text(encoding="utf-8"))
    cands = snap["candidates"]
    ranked = sorted(
        (c for c in cands.values() if c.get("eligible", True)),
        key=lambda c: -c["score"]["priority"],
    )[: a.top]
    ids = list(
        dict.fromkeys(
            snap["release"]
            + list((snap.get("watchlist") or {}).values())
            + [c["id"] for c in ranked]
        )
    )
    try:
        ema = extra.ema_index(ENRICH_CACHE)
    except Exception as exc:
        print(f"EMA недоступна: {type(exc).__name__}")
        ema = None
    enr_all = snap.setdefault("enrichment", {})
    stats = {
        "checked": 0,
        "opentargets": 0,
        "pubchem": 0,
        "ema": 0,
        "fda_label": 0,
        "russia_trials": 0,
        "errors": 0,
    }
    for cid in ids:
        enr = enr_all.setdefault(cid, {"sources": [], "errors": []})
        data, errors = collect(cands[cid], enr, ema)
        enr["extra"] = data
        enr.setdefault("errors", []).extend(errors)
        stats["checked"] += 1
        stats["errors"] += len(errors)
        for k in ("opentargets", "pubchem", "ema", "fda_label"):
            stats[k] += k in data
        stats["russia_trials"] += bool((data.get("trials_world") or {}).get("n_russia"))
    snap["sources"].setdefault("enrichment", {})["extra"] = stats
    out = rescore(a.snapshot, a.previous, source=snap)
    print(f"дополнено {stats}, срез {out.name if out else a.snapshot.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
