"""Российские данные команды в досье и перенос ненайденных данных между срезами."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from app.radar import snapshot
from app.radar.dossier import _ru_check, deal_readiness

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import import_ru_data  # noqa: E402


def test_has_data_ignores_meta_and_empty():
    assert not snapshot.has_data({"checked_at": "x", "query": "q", "hits": [], "n_ru_ea": 0})
    assert not snapshot.has_data({"error": "Timeout", "registered": False})
    assert snapshot.has_data({"registered": True})
    assert snapshot.has_data([{"url": "u", "title": "T"}])


def test_carry_forward_keeps_found_data():
    prev = {
        "period": {"to": "2026-12-02"},
        "enrichment": {
            "a": {
                "rospatent": {"n_ru_ea": 2, "hits": [{"id": "EA1"}]},
                "ru": {"price": {"registered": True, "url": "p"}, "guidelines": [{"id": 1}]},
                "publications": {"count": 1, "items": [{"url": "old"}]},
            },
            "gone": {"rospatent": {"n_ru_ea": 1}},
        },
    }
    cur = {
        "candidates": {"a": {}},
        "enrichment": {
            "a": {
                "rospatent": {"n_ru_ea": 0, "hits": [], "query": "a"},  # сегодня не нашли
                "ru": {"error": "Timeout", "icd": ["D60"], "guidelines": []},  # цены не ответили
                "publications": {"count": 1, "items": [{"url": "new"}]},  # новое важнее
            }
        },
    }
    moved = snapshot.carry_forward(prev, cur)
    a = cur["enrichment"]["a"]
    assert moved == 3
    assert a["rospatent"]["n_ru_ea"] == 2
    assert a["ru"]["price"]["registered"] and a["ru"]["guidelines"] == [{"id": 1}]
    assert a["publications"]["items"] == [{"url": "new"}]
    assert a["carried"] == {
        "rospatent": "2026-12-02",
        "ru.price": "2026-12-02",
        "ru.guidelines": "2026-12-02",
    }
    assert "gone" not in cur["enrichment"]  # молекулы нет в новом срезе


def test_carry_forward_keeps_original_date():
    prev = {
        "period": {"to": "2026-12-02"},
        "enrichment": {"a": {"rospatent": {"n_ru_ea": 2}, "carried": {"rospatent": "2026-11-30"}}},
    }
    cur = {"candidates": {"a": {}}, "enrichment": {}}
    snapshot.carry_forward(prev, cur)
    assert cur["enrichment"]["a"]["carried"]["rospatent"] == "2026-11-30"


def test_import_merges_known_fields_only():
    target = {"x": {"team_action": "оставить"}}
    incoming = {
        "_verified_release": {"version": "v1", "checked_at": "2026-12-03"},
        "x": {"cohort": "К", "rf_evidence": [{"field": "price"}], "junk": 1},
    }
    out, changed = import_ru_data.merge(target, incoming)
    assert changed == ["x"]
    assert out["x"]["team_action"] == "оставить" and out["x"]["cohort"] == "К"
    assert "junk" not in out["x"] and "v1" in out["x"]["_source_note"]


def test_ru_check_and_deal_readiness_use_team_data():
    ctx = {
        "rf_evidence": [{"field": "price", "text": "Цена", "url": "u"}],
        "rf_review": {"text": "Вывод", "url": "r"},
        "grls_checked": "2026-12-03",
        "grls_registered": None,
        "grls_summary": "Совпадений нет",
        "grls_url": "g",
        "patents": "Действует EA 1",
        "patent_documents": [{"id": "EA1", "url": "e"}],
        "verified_on": "2026-12-03",
    }
    r = _ru_check(ctx)
    assert r["grls"]["summary"] == "Совпадений нет" and len(r["evidence"]) == 1
    assert _ru_check({}) is None
    d = deal_readiness({}, {"constraints": [], "axes": {}}, [], {}, {}, ctx)
    st = {i["key"]: (i["status"], i["text"]) for i in d["items"]}
    assert st["patents"] == ("risk", "Действует EA 1")
    assert st["ru_reg"] == ("ok", "Совпадений нет")


def test_release_molecules_have_team_data():
    ctx = json.loads((snapshot.RF_CONTEXT).read_text(encoding="utf-8"))
    for key in ("afimetoran", "bomedemstat", "linperlisib", "ivarmacitinib"):
        assert ctx[key]["rf_evidence"] and ctx[key]["rf_gaps"] and ctx[key]["patent_documents"]
    assert ctx["surabgene-lomparvovec"]["rf_evidence"]


def test_card_rows_use_ru_evidence():
    from app.radar import card

    ev = [
        {"field": "demand", "text": "3 000 пациентов", "id": "Форма 12"},
        {"field": "price", "text": "379,46 ₽", "id": "Реестр"},
    ]
    doc = {
        "candidate": {"name": "x", "aliases": [], "conditions": ["C"], "sponsors": []},
        "sections": {
            "product_hypothesis": {"action": "наблюдать", "main_reason": "r", "axes": {}},
            "drug_and_regimen": {"comparator_rf": "гидроксихлорохин"},
        },
        "ru_check": {"evidence": ev},
    }
    rows = {r["n"]: r for b in card.build(doc)["blocks"] for r in b["rows"]}
    assert rows["7"]["value"] == "3 000 пациентов" and rows["7"]["source"] == "Форма 12"
    assert rows["8"]["value"] == "Лечение в России сейчас: гидроксихлорохин"
    assert rows["13"]["value"].endswith("379,46 ₽") and rows["13"]["basis"] == "факт"
    assert rows["14в"]["value"] == "нет данных"


def test_verified_rf_data_becomes_fact_in_score():
    from app.radar.scoring import rf_need_axis, rights_axis

    patent = {"id": "EA 037530 B1", "url": "u"}
    block = {"source": "EA 037530 B1", "status": "confirmed"}
    ax = rights_axis(None, [], {"patent_documents": [patent], "route_blocks": [block]})
    assert ax["basis"] == "fact" and ax["value"] == 0.3
    ax = rights_axis(None, [], {"patent_documents": [patent]})
    assert ax["basis"] == "fact" and ax["value"] == 0.5

    evidence = [{"field": "alternative", "url": "u"}]
    ax = rf_need_axis({"comparator_rf": "стандарт", "rf_evidence": evidence})
    assert ax["basis"] == "fact" and ax["value"] == 0.5
    assert rf_need_axis({"grls_registered": True})["value"] == 0.25
    # ручная оценка важнее проверки
    assert rf_need_axis({"unmet_need": 0.9, "grls_registered": True})["basis"] == "manual"
