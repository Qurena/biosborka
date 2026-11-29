"""Справочник «уже одобрено в США» для фильтра новизны (кейс: единица отбора — новая молекула).

Берёт официальную полную выгрузку Drugs@FDA (openFDA bulk download) и сохраняет активные
вещества всех заявок (NDA, ANDA, BLA), у которых есть одобрение раньше даты cutoff.

    python scripts/build_known_drugs.py --cutoff 2026-11-01
"""

from __future__ import annotations

import argparse
import io
import json
import re
import urllib.request
import zipfile
from pathlib import Path

URL = "https://download.open.fda.gov/drug/drugsfda/drug-drugsfda-0001-of-0001.json.zip"
OUT = Path(__file__).resolve().parents[1] / "app" / "radar" / "reference" / "known_approved_us.json"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cutoff", required=True, help="YYYY-MM-DD: одобрения строго раньше даты")
    args = ap.parse_args(argv)
    cutoff = args.cutoff.replace("-", "")
    req = urllib.request.Request(URL, headers={"User-Agent": "biosborka-radar/0.1"})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
        blob = resp.read()
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        data = json.loads(zf.read(zf.namelist()[0]))
    names: set[str] = set()
    for app in data["results"]:
        approved = [
            s.get("submission_status_date", "")
            for s in app.get("submissions", []) or []
            if s.get("submission_status") == "AP"
        ]
        if not approved or min(approved) >= cutoff:
            continue
        for prod in app.get("products", []) or []:
            for ing in prod.get("active_ingredients", []) or []:
                if ing.get("name"):
                    for part in re.split(r";|,", ing["name"]):
                        if part.strip():
                            names.add(part.strip().lower())
        for g in (app.get("openfda") or {}).get("generic_name", []) or []:
            names.add(g.lower())
    OUT.write_text(
        json.dumps(
            {
                "source": URL,
                "meta_last_updated": data.get("meta", {}).get("last_updated"),
                "cutoff": args.cutoff,
                "count": len(names),
                "names": sorted(names),
            },
            ensure_ascii=False,
            indent=0,
        ),
        encoding="utf-8",
    )
    print(f"{len(names)} веществ → {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
