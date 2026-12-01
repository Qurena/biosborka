"""Проверка ссылок на источники в справочнике и ручных данных: отвечает ли адрес.

    python scripts/check_links.py [--json отчёт.json]

Сайт, который отвечает кодом 403 или закрыт проверкой на робота, отмечается отдельно:
ссылка может быть верной, но проверить её автоматически нельзя.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    *sorted((ROOT / "app/radar/reference/case_prostate").glob("*.json")),
    ROOT / "radar_inputs/rf_context.json",
    *sorted((ROOT / "radar_inputs/curated").glob("*.json")),
]
URL = re.compile(r"https?://\S+")


def strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from strings(x)


def check(url: str) -> tuple[str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (link check)"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return url, str(r.status)
    except urllib.error.HTTPError as e:
        return url, str(e.code)
    except Exception as e:  # сеть, TLS, таймаут
        return url, type(e).__name__


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    urls: dict[str, set[str]] = {}
    for f in FILES:
        if f.exists():
            for text in strings(json.loads(f.read_text(encoding="utf-8"))):
                for u in URL.findall(text):
                    urls.setdefault(u.rstrip(".,;]"), set()).add(f.name)
    with ThreadPoolExecutor(8) as ex:
        res = dict(ex.map(check, sorted(urls)))
    ok = [u for u, s in res.items() if s.startswith(("2", "3"))]
    blocked = [u for u, s in res.items() if s in ("401", "403", "429")]
    bad = [u for u, s in res.items() if u not in ok and u not in blocked]
    sys.stdout.reconfigure(encoding="utf-8")
    print(
        f"ссылок {len(res)}: открываются {len(ok)}, "
        f"сайт не пускает робота {len(blocked)}, не открываются {len(bad)}"
    )
    for u in bad:
        print(f"  {res[u]:>16}  {u}  ({', '.join(sorted(urls[u]))})")
    if a.json:
        report = {"ok": ok, "blocked": blocked, "bad": {u: res[u] for u in bad}}
        a.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
