"""Российские источники: разбор реестра цен ЖНВЛП, коды МКБ и подбор клинических рекомендаций."""

from app.radar import scoring
from app.radar.sources import ru_pharma

ROW = (
    "<tr><td>Энзалутамид-Промомед Номер реестровой записи:1000 Лекарственная форма, дозировка, "
    "упаковка (полная):капсулы, 40 мг, 28.0 шт. — банка (1) — пачка картонная МНН: Энзалутамид "
    "Владелец РУ/производитель/упаковщик/Выпускающий контроль: ООО «ПРОМОМЕД РУС», Россия "
    "Предельная цена руб. без НДС: 19 467,50</td><td>Дата регистрации цены: 01 июня 2026 Д"
    "Номер РУ: ЛП-№(013680)-(РГ-RU) Номер решения: 1</td></tr>"
)


def test_price_register_row_is_parsed():
    rec = ru_pharma.parse_pots(f"<table>{ROW}{ROW}</table>")
    assert len(rec) == 2
    r = rec[0]
    assert r["trade_name"] == "Энзалутамид-Промомед" and r["mnn"] == "Энзалутамид"
    assert r["price_rub"] == 19467.5 and r["reg_number"] == "ЛП-№(013680)-(РГ-RU)"
    assert r["price_date"] == "01 июня 2026"


def test_icd_keywords_are_specific_and_skip_vague_conditions():
    k = ru_pharma.keyword_icd
    assert k("Metastatic Castration-resistant Prostate Cancer") == ["C61"]
    assert k("Pulmonary Arterial Hypertension (PAH)") == ["I27"]  # не I10
    assert k("HIV-1-Infection")[0] == "B20"
    assert k("advanced solid tumors") == [] and k("Healthy Volunteers") == []


def test_guidelines_match_by_three_char_code():
    recs = [
        {
            "id": "12_3",
            "name": "Рак предстательной железы",
            "Mkb": ["C61", "D40.0"],
            "publish_date": "/Date(1704067200000)/",
        },
        {"id": "9_1", "name": "Другое", "Mkb": ["J45"], "publish_date": "/Date(1600000000000)/"},
    ]
    gl = ru_pharma.guidelines_for(["C61"], recs)
    assert [g["id"] for g in gl] == ["12_3"]
    assert gl[0]["published"] == "2024-01-01" and gl[0]["url"].endswith("12_3")


def test_access_axis_uses_russian_sources():
    reg = {
        "enrichment": {
            "ru": {"price": {"registered": True, "n_records": 3, "reg_numbers": ["ЛП-1"]}}
        }
    }
    assert scoring.rf_need_axis(reg)["value"] == 0.25
    gl = {
        "enrichment": {
            "ru": {"icd": ["C61"], "guidelines": [{"name": "Рак предстательной железы"}]}
        }
    }
    assert scoring.rf_need_axis(gl)["value"] == 0.5
    none = {"enrichment": {"ru": {"icd": ["H35"], "guidelines": []}}}
    assert scoring.rf_need_axis(none)["value"] == 0.75
    assert scoring.rf_need_axis({})["value"] is None
