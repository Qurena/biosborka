"""Прогон тестов радара → app/web/static/quality.json (экран «Методология и качество»).

    python scripts/quality_report.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "app" / "web" / "static" / "quality.json"
ABOUT = {
    "test_scale.py": "Шкала 0–100: 8 контрольных профилей команды, интервалы, стопы, деньги",
    "test_pharmacoecon.py": "Формулы организаторов (840/504/403, 240, CER/ICER/QALY, бюджет) и "
                            "модель команды (712,5; 64,125 млн; лицензия +16,96 / −21,35 млн)",
    "test_radar_core.py": "События, три даты, причины остановки, склейка кодов и zh/ja, diff",
    "test_radar_app.py": "API и интерфейс: выпуск, фильтры, досье, пересчёт вывода, запуск среза",
    "test_radar_api.py": "API на реальных срезах из репозитория",
    "test_http_and_isolation.py": "Загрузчик: повторы, лимиты, кэш; приложение без БД-стека",
}


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "junit.xml"
        t0 = datetime.now()
        proc = subprocess.run([sys.executable, "-m", "pytest", "tests/radar", "-q",
                               f"--junitxml={xml_path}"], cwd=ROOT)
        seconds = (datetime.now() - t0).total_seconds()
        root = ET.parse(xml_path).getroot()
    suites: dict[str, dict] = {}
    for case in root.iter("testcase"):
        file = case.get("classname", "").split(".")[-1] + ".py"
        s = suites.setdefault(file, {"file": file, "passed": 0, "total": 0,
                                     "about": ABOUT.get(file, "")})
        s["total"] += 1
        if not any(ch.tag in ("failure", "error") for ch in case) and \
                not any(ch.tag == "skipped" for ch in case):
            s["passed"] += 1
    total = sum(s["total"] for s in suites.values())
    passed = sum(s["passed"] for s in suites.values())
    OUT.write_text(json.dumps({"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                               "total": total, "passed": passed, "seconds": seconds,
                               "suites": sorted(suites.values(), key=lambda s: s["file"])},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{passed}/{total} → {OUT}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
