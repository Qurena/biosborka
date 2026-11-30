"""FDA Orange Book (открытая выгрузка): патенты США на одобренные препараты и сроки их
окончания. Для новых одобрений это главный открытый сигнал о патентной защите молекулы.

Файл скачивается один раз (около 1 МБ ZIP) и кэшируется. Ключ поиска — действующее вещество.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime
from pathlib import Path

URL = "https://www.fda.gov/media/76860/download"


def parse(zip_bytes: bytes) -> dict[str, dict]:
    """{вещество: {"trade_names": [...], "patents": [{"no", "expires", "substance", "product"}]}}"""
    zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = {n.lower(): n for n in zf.namelist()}
    products = zf.read(names["products.txt"]).decode("latin-1").splitlines()
    patents = zf.read(names["patent.txt"]).decode("latin-1").splitlines()
    head = products[0].split("~")
    ing_i, appl_i = head.index("Ingredient"), head.index("Appl_No")
    trade_i = head.index("Trade_Name")
    appl_to_ing: dict[str, set[str]] = {}
    trade: dict[str, str] = {}
    for line in products[1:]:
        f = line.split("~")
        if len(f) <= max(ing_i, appl_i):
            continue
        for ing in f[ing_i].split(";"):
            appl_to_ing.setdefault(f[appl_i], set()).add(ing.strip().lower())
        trade[f[appl_i]] = f[trade_i]
    ph = patents[0].split("~")
    a_i, no_i = ph.index("Appl_No"), ph.index("Patent_No")
    exp_i = ph.index("Patent_Expire_Date_Text")
    ds_i, dp_i = ph.index("Drug_Substance_Flag"), ph.index("Drug_Product_Flag")
    out: dict[str, dict] = {}
    for line in patents[1:]:
        f = line.split("~")
        if len(f) <= exp_i:
            continue
        try:
            exp = datetime.strptime(f[exp_i].strip(), "%b %d, %Y").date().isoformat()
        except ValueError:
            continue
        for ing in appl_to_ing.get(f[a_i], ()):
            rec = out.setdefault(ing, {"trade_names": set(), "patents": {}})
            rec["trade_names"].add(trade.get(f[a_i], ""))
            rec["patents"][f[no_i]] = {
                "no": f[no_i],
                "expires": exp,
                "substance": f[ds_i] == "Y",
                "product": f[dp_i] == "Y",
            }
    return {
        k: {
            "trade_names": sorted(v["trade_names"] - {""}),
            "patents": sorted(v["patents"].values(), key=lambda p: p["expires"]),
        }
        for k, v in out.items()
    }


def load(cache_dir: Path | None, fetcher=None) -> dict[str, dict]:
    from app.radar.sources.http import fetch

    path = cache_dir / "orange_book.zip" if cache_dir else None
    if path is not None and path.exists():
        data = path.read_bytes()
    else:
        data = (fetcher or fetch)(URL)
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return parse(data)


def lookup(index: dict[str, dict], names: list[str]) -> dict | None:
    for n in names:
        key = n.strip().lower()
        for cand in (key, key.split(" ")[0]):
            if cand in index:
                rec = index[cand]
                last = rec["patents"][-1]["expires"] if rec["patents"] else None
                return {
                    "ingredient": cand,
                    "trade_names": rec["trade_names"],
                    "patents": rec["patents"][:10],
                    "n_patents": len(rec["patents"]),
                    "last_expiry": last,
                    "substance_patent": any(p["substance"] for p in rec["patents"]),
                }
    return None
