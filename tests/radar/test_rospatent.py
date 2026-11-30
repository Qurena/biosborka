"""Роспатент: запрос, транслитерация МНН, разбор ответа, кэш без ключа, влияние на права."""

import json
from collections import Counter

from app.radar import enrich, scoring
from app.radar.sources import rospatent
from tests.radar.test_enrich import cand

KEY = "test-jwt-not-real"
BODY = {
    "total": 3,
    "available": 3,
    "hits": [
        {
            "id": "RU2800000C2_20240101",
            "common": {
                "publishing_office": "RU",
                "kind": "C2",
                "publication_date": "2024.01.01",
                "application": {"filing_date": "2021.05.05"},
            },
            "biblio": {
                "ru": {"title": "ПРОИЗВОДНЫЕ ТЕСТИНИБА", "patentee": [{"name": "Акме (US)"}]}
            },
        },
        {
            "id": "EA0000040000B1_20230301",
            "common": {"publishing_office": "EA", "kind": "A1", "publication_date": "2023.03.01"},
            "biblio": {"en": {"title": "TESTINIB SALTS"}},
        },
        {
            "id": "UA0000000001C2_20200101",
            "common": {"publishing_office": "UA", "kind": "C2", "publication_date": "2020.01.01"},
            "biblio": {"ru": {"title": "ДРУГОЕ"}},
        },
    ],
}


def test_translit_inn():
    assert rospatent.translit_inn("bezuclastinib") == "безукластиниб"
    assert rospatent.translit_inn("pociredir") == "поциредир"
    assert rospatent.translit_inn("TX-101") is None


def test_build_query_has_codes_and_russian_name():
    q = rospatent.build_query(["testinib", "TX-101", "ab"])
    assert q == '"testinib" OR "TX-101" OR "тестиниб"'


def test_no_key_means_skip(monkeypatch):
    monkeypatch.delenv("ROSPATENT_API_KEY", raising=False)
    assert rospatent.search(["testinib"], None) is None


def test_search_summary_and_cache_without_key(tmp_path):
    calls = []

    def post(url, payload, key):
        calls.append((url, payload, key))
        return BODY

    r = rospatent.search(["testinib", "TX-101"], tmp_path, key=KEY, post=post)
    assert calls[0][0].endswith("/patsearch/v0.2/search")
    assert calls[0][1]["datasets"] == ["ru_since_1994", "cis"] and calls[0][2] == KEY
    assert r["n_ru_ea"] == 2 and r["n_granted"] == 1 and r["total"] == 3
    assert r["latest"]["url"] == "https://searchplatform.rospatent.gov.ru/doc/RU2800000C2_20240101"
    assert r["latest"]["holders"] == ["Акме (US)"] and r["latest"]["published"] == "2024-01-01"
    # повтор — из кэша, без запроса; ключа в кэше нет
    r2 = rospatent.search(["testinib", "TX-101"], tmp_path, key=KEY, post=post)
    assert len(calls) == 1 and r2["n_granted"] == 1
    cached = "".join(p.read_text(encoding="utf-8") for p in tmp_path.iterdir())
    assert KEY not in cached and "Bearer" not in cached


def _rights(rp):
    c = cand(modality="small_molecule")
    sc = scoring.score_candidate(
        c, [], scoring.load_profile(), Counter(), {"enrichment": {"rospatent": rp}}
    )
    return sc["axes"]["rights"]


def test_rights_from_rospatent():
    found = rospatent.summarize(BODY, "q", None)
    ax = _rights(found)
    assert ax["value"] == 0.3 and ax["basis"] == "fact" and "лицензия" in ax["why"]
    none = rospatent.summarize({"total": 0, "hits": []}, "q", None)
    ax = _rights(none)
    assert ax["value"] == 0.75 and ax["basis"] == "proxy" and "поверенный" in ax["why"]


def test_enrich_uses_rospatent_when_key_set(monkeypatch):
    monkeypatch.setenv("ROSPATENT_API_KEY", KEY)
    monkeypatch.setattr(rospatent, "_post", lambda url, payload, key: BODY)
    r = enrich.enrich_candidate(cand(), None, lambda url, cache=None: ({}, "t"))
    assert r["rospatent"]["n_granted"] == 1
    assert any(s["name"] == "Роспатент" for s in r["sources"])


def test_enrich_records_rospatent_error(monkeypatch):
    monkeypatch.setenv("ROSPATENT_API_KEY", KEY)

    def boom(url, payload, key):
        raise PermissionError("401")

    monkeypatch.setattr(rospatent, "_post", boom)
    r = enrich.enrich_candidate(cand(), None, lambda url, cache=None: ({}, "t"))
    assert r["rospatent"] is None and any("Роспатент" in e for e in r["errors"])


def test_service_reads_key_from_untracked_file():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    unit = (root / "deploy/radar/biosborka-radar.service").read_text(encoding="utf-8")
    assert "EnvironmentFile=-/opt/biosborka/shared/secrets.env" in unit
    assert ".env" in (root / ".gitignore").read_text(encoding="utf-8")
    assert "ROSPATENT_API_KEY=" not in json.dumps(
        [p.read_text(encoding="utf-8", errors="ignore") for p in (root / "deploy/radar").iterdir()]
    )
