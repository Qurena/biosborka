"""Дополнительные открытые источники: разбор ответов без сети."""

import zipfile

from app.radar.sources import extra


def test_ctgov_landscape_counts_countries_and_russia(monkeypatch):
    body = {
        "totalCount": 3,
        "studies": [
            {
                "protocolSection": {
                    "identificationModule": {"nctId": "NCT1", "briefTitle": "A"},
                    "statusModule": {"overallStatus": "RECRUITING"},
                    "designModule": {"phases": ["PHASE2"]},
                    "contactsLocationsModule": {
                        "locations": [{"country": "Russian Federation"}, {"country": "Germany"}]
                    },
                }
            },
            {
                "protocolSection": {
                    "identificationModule": {"nctId": "NCT2"},
                    "designModule": {"phases": ["PHASE3"]},
                    "contactsLocationsModule": {"locations": [{"country": "Germany"}]},
                }
            },
        ],
    }
    monkeypatch.setattr(extra, "get_json", lambda url, cache=None, **k: (body, "t"))
    r = extra.ctgov_landscape("testinib", None)
    assert r["total"] == 3 and r["n_russia"] == 1 and r["russia"][0]["nct"] == "NCT1"
    assert r["countries"]["Germany"] == 2 and r["phases"] == {"PHASE2": 1, "PHASE3": 1}


def test_xlsx_reader_and_ema_lookup(tmp_path, monkeypatch):
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" t="s"><v>2</v></c>'
        '<c r="C2" t="s"><v>3</v></c><c r="D2" t="s"><v>4</v></c></row>'
        '<row r="3"><c r="A3" t="s"><v>5</v></c><c r="B3" t="s"><v>6</v></c>'
        '<c r="C3" t="s"><v>7</v></c><c r="D3" t="s"><v>8</v></c></row>'
        "</sheetData></worksheet>"
    )
    strings = [
        "Content type:",
        "Category",
        "Name of medicine",
        "Medicine status",
        "International non-proprietary name (INN) / common name",
        "Human",
        "Testa",
        "Authorised",
        "testinib",
    ]
    sst = (
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{s}</t></si>" for s in strings)
        + "</sst>"
    )
    path = tmp_path / "ema_medicines.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/sharedStrings.xml", sst)
    idx = extra.ema_index(tmp_path)
    hit = extra.ema_lookup(idx, ["Testinib"])
    assert hit["records"][0]["name"] == "Testa" and hit["records"][0]["status_ru"] == "одобрен"


def test_russia_links_use_russian_name():
    r = extra.russia_links("bomedemstat", "бомедемстат")
    assert "grls.minzdrav.gov.ru" in r["grls"] and "%D0%B1" in r["grls"]
    assert r["query"] == "бомедемстат" and "капчей" in r["note"]
