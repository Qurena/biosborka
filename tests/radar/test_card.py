"""Карточка препарата в формате заказчика: пункты, основания и выгрузка в Excel."""

import io
import zipfile

from app.radar import card, xlsx


def _doc(demand=None, ru=None):
    return {
        "candidate": {
            "id": "testinib",
            "name": "testinib",
            "aliases": ["testinib"],
            "modality": "small_molecule",
            "conditions": ["Prostate Cancer"],
            "sponsors": ["Acme"],
        },
        "molecule": {
            "mechanisms": [{"moa": "AR degrader"}],
            "competitors": {"n_approved": 0, "top": []},
            **({"ru": ru} if ru else {}),
        },
        "technology": {"entry": "быстрый вход", "route": "Синтез освоен."},
        "sections": {
            "clinical_readout": None,
            "rf_demand_monthly": demand,
            "product_hypothesis": {
                "action": "лицензирование",
                "main_reason": "Права у партнёра.",
                "axes": {},
            },
        },
    }


def test_card_has_all_points_and_never_invents_values():
    k = card.build(_doc())
    nums = [r["n"] for b in k["blocks"] for r in b["rows"]]
    assert nums == [
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
        "8",
        "9",
        "10",
        "11",
        "12",
        "13",
        "14а",
        "14б",
        "14в",
        "15",
        "16",
    ]
    rows = {r["n"]: r for b in k["blocks"] for r in b["rows"]}
    assert rows["4"]["basis"] == "нет данных" and rows["4"]["value"] == "нет данных"
    assert rows["13"]["basis"] == "нет данных"  # без сценария цены нет
    assert k["title"].startswith("Тестиниб") and k["conclusion"].startswith("Лицензия")


def test_card_uses_demand_scenario_and_russian_register():
    from app.radar import pharmacoecon

    inp = pharmacoecon.DemandInputs(
        annual_new_entries=1000,
        access_share=0.5,
        uptake_share=0.2,
        months_on_therapy=6,
        launch_year=2028,
        conventional_price_per_patient_month=50000,
        horizon_years=3,
    )
    dm = pharmacoecon.demand(inp)
    ru = {
        "price": {"registered": False, "n_records": 0},
        "icd": ["C61"],
        "guidelines": [{"name": "Рак предстательной железы"}],
    }
    k = card.build(_doc(dm, ru))
    rows = {r["n"]: r for b in k["blocks"] for r in b["rows"]}
    assert rows["9"]["value"] == "10%" and rows["9"]["basis"] == "допущение"
    assert rows["14б"]["value"].startswith("Нет") and rows["14б"]["basis"] == "факт"
    assert "Рак предстательной железы" in rows["8"]["value"]
    assert rows["15"]["value"] != "нет данных"


def test_card_workbook_is_a_valid_xlsx():
    body = xlsx.card_workbook(card.build(_doc()))
    z = zipfile.ZipFile(io.BytesIO(body))
    assert {"xl/workbook.xml", "xl/worksheets/sheet1.xml", "[Content_Types].xml"} <= set(
        z.namelist()
    )
    sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "КАРТОЧКА ПРЕПАРАТА" in sheet and "17. Итоговое заключение" in sheet
