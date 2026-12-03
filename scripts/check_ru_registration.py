"""Сверить препараты сравнения из справочника с реестром предельных цен ЖНВЛП.

Для каждого вещества сохраняет число записей, номера регистрационных удостоверений, диапазон
цены упаковки и дату проверки. Запись в реестре цен подтверждает регистрацию в России без
капчи ГРЛС. Отсутствие записи значит только то, что препарата нет в перечне ЖНВЛП с ценой.

    python scripts/check_ru_registration.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.radar.snapshot import ENRICH_CACHE  # noqa: E402
from app.radar.sources import ru_pharma  # noqa: E402
from app.radar.sources.http import utc_now_iso  # noqa: E402

PATH = ROOT / "app/radar/reference/case_prostate/rf_registration.json"


def main() -> int:
    rows = json.loads(PATH.read_text(encoding="utf-8"))
    found = 0
    for r in rows:
        # «Олапариб моно и +абиратерон» → «Олапариб»; «Радий-223» → «Радия хлорид»
        inn = re.split(r"[\s+(]", r["inn"].strip())[0]
        inn = {"Радий-223": "Радия хлорид", "177Lu-PSMA-617": "Лютеций"}.get(inn, inn)
        try:
            pr = ru_pharma.price_register(inn, ENRICH_CACHE)
        except Exception as exc:  # сайт недоступен: оставляем прежний статус
            print(f"{inn}: ошибка {type(exc).__name__}")
            continue
        r["price_register"] = {
            "url": pr["url"],
            "checked_at": utc_now_iso()[:10],
            "n_records": pr["n_records"],
            "reg_numbers": pr["reg_numbers"][:4],
            "price_min_rub": pr["price_min_rub"],
            "price_max_rub": pr["price_max_rub"],
            "trade_names": sorted({x["trade_name"] for x in pr["records"]})[:4],
        }
        if pr["registered"]:
            found += 1
            r["grls_status"] = "зарегистрирован, подтверждено реестром цен ЖНВЛП"
        print(f"{inn}: {pr['n_records']} записей, {pr['reg_numbers'][:2]}")
    PATH.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"подтверждено {found} из {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
