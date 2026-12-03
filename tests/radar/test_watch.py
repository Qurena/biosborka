"""Подписки, оповещения, дайджест, лента патентного права и надбавка поздним фазам."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.radar import scoring, watch
from app.radar.sources import patent_law


@pytest.fixture(autouse=True)
def tmp_watch(tmp_path, monkeypatch):
    monkeypatch.setattr(watch, "WATCH_DIR", tmp_path / "watch")
    monkeypatch.setattr(scoring, "SETTINGS_PATH", tmp_path / "settings.json")
    return tmp_path


def cand(cid, prio, action="наблюдать", events=(), axes=None):
    return {
        "id": cid,
        "name": cid.upper(),
        "eligible": True,
        "event_ids": list(events),
        "score": {
            "priority": prio,
            "action": action,
            "main_reason": "причина",
            "axes": {k: {"value": v} for k, v in (axes or {}).items()},
        },
    }


def snap(cands, events=None, release=()):
    return {
        "candidates": {c["id"]: c for c in cands},
        "events": events or {},
        "release": list(release),
    }


EV_RESULTS = {
    "type": "results_posted",
    "title": "Результаты NCT1",
    "source": {"url": "https://x/1"},
}
EV_STOP_MONEY = {
    "type": "trial_stopped",
    "title": "Стоп",
    "details": {"why_stopped": "Business decision"},
}
EV_STOP_SAFETY = {
    "type": "trial_stopped",
    "title": "Стоп",
    "details": {"why_stopped": "safety concerns"},
}
EV_P1 = {"type": "trial_registered", "phase": "Phase 1", "title": "Новое I"}
EV_P3 = {"type": "trial_registered", "phase": "Phase 3", "title": "Новое III"}


def test_subscribe_roundtrip():
    watch.subscribe("a", "A")
    watch.subscribe("b", "B")
    watch.subscribe("a", "A")
    assert [s["id"] for s in watch.subscriptions()] == ["b", "a"]
    watch.unsubscribe("b")
    assert [s["id"] for s in watch.subscriptions()] == ["a"]


def test_key_events_only_no_noise():
    prev = snap([cand("a", 50)])
    cur = snap(
        [cand("a", 50, events=["e1", "e2", "e3"])],
        {"e1": EV_RESULTS, "e2": EV_P1, "e3": EV_P3},
    )
    out = watch.compute_alerts(prev, cur, ["a"], "2026-12-03", {"a": "key"})
    kinds = sorted(a["kind"] for a in out)
    assert kinds == ["new_trial", "results"]  # I фаза шумом не считается
    res = next(a for a in out if a["kind"] == "results")
    assert res["severity"] == "high" and res["url"] == "https://x/1"
    assert "Приоритет не изменился" in res["text"]


def test_finance_signal_vs_safety_stop():
    assert watch._event_alert(EV_STOP_MONEY, {})["kind"] == "finance"
    assert watch._event_alert(EV_STOP_SAFETY, {})["kind"] == "stopped"


def test_route_and_priority_alerts_explain_change():
    prev = snap([cand("a", 40, axes={"clinical": 0.5}), cand("b", 40)])
    cur = snap([cand("a", 47, "лицензирование", axes={"clinical": 0.8}), cand("b", 45)])
    out = {a["molecule_id"]: a for a in watch.compute_alerts(prev, cur, ["a", "b"], "2026-12-03")}
    assert out["a"]["kind"] == "route" and "ждать данных → лицензия" in out["a"]["title"]
    assert "Приоритет 40 → 47" in out["a"]["text"]
    assert out["b"]["kind"] == "priority" and out["b"]["title"] == "Приоритет вырос на 5"


def test_small_moves_and_unsubscribed_are_silent():
    prev = snap([cand("a", 40), cand("b", 40)])
    cur = snap([cand("a", 41), cand("b", 60)])
    assert watch.compute_alerts(prev, cur, ["a"], "d", {"a": "key"}) == []
    # в режиме «все изменения» малый сдвиг виден сводкой низкой важности
    out = watch.compute_alerts(prev, cur, ["a"], "d")
    assert [(x["kind"], x["severity"]) for x in out] == [("change", "low")]
    assert "приоритет 40 → 41" in out[0]["text"].lower()


def test_alerts_dedupe():
    a = {"id": "x", "date": "d"}
    watch.save_alerts([a])
    watch.save_alerts([a, {"id": "y", "date": "d"}])
    assert [x["id"] for x in watch.alerts()] == ["y", "x"]


def test_digest_strongest_moves_first():
    prev = snap([cand("a", 40), cand("b", 40), cand("c", 40)], release=["a"])
    cur = snap([cand("a", 44), cand("b", 30), cand("c", 41)], release=["a", "b"])
    d = watch.build_digest(prev, cur, "2026-12-03", [], [])
    assert [m["id"] for m in d["moves"]] == ["b", "a"]
    assert d["moves"][0]["delta"] == -10
    assert d["new_in_release"] == [{"id": "b", "name": "B"}]
    watch.save_digest(d)
    assert watch.latest_digest()["date"] == "2026-12-03"


def test_patent_law_first_run_not_new():
    _, fresh = watch.merge_patent_law([{"id": "1"}], "d1")
    assert fresh == []
    _, fresh = watch.merge_patent_law([{"id": "1"}, {"id": "2"}], "d2")
    assert [x["id"] for x in fresh] == ["2"]
    assert watch.patent_law()[0]["first_seen"] == "d2"


def test_pravo_parsing_filters_migrant_patents():
    body = {
        "items": [
            {
                "eoNumber": "001",
                "complexName": "Об изменении порядка уплаты патентных пошлин",
                "documentDate": "2026-11-20T00:00:00",
                "publishDateShort": "2026-11-25T00:00:00",
            },
            {
                "eoNumber": "002",
                "complexName": "О патенте на работу иностранными гражданами",
                "documentDate": "",
                "publishDateShort": "",
            },
        ]
    }

    def fetcher(url):
        return json.dumps(body).encode()

    out = patent_law.pravo_acts(fetcher)
    assert [x["id"] for x in out] == ["pravo:001"]
    assert out[0]["published"] == "2026-11-25" and out[0]["url"].endswith("/document/001")


def test_news_relevance_filter():
    page = (
        '<a href="/news/1">Изменения в порядке экспертизы заявок на изобретения</a>'
        '<a href="/news/2">Приглашаем на вебинар для студентов и школьников</a>'
    ).encode()
    out = patent_law.news(lambda url: page)
    assert {x["title"] for x in out} == {"Изменения в порядке экспертизы заявок на изобретения"}


def test_phase_boost_from_settings_and_note():
    assert scoring.load_profile()["phase_boost"]["Phase 3"] == 0.1
    scoring.SETTINGS_PATH.write_text(
        json.dumps({"phase_boost": {"Phase 3": 0.0}}), encoding="utf-8"
    )
    assert scoring.load_profile()["phase_boost"]["Phase 3"] == 0.0
    assert scoring.load_profile()["phase_boost"]["Phase 2"] == 0.05


def test_settings_api_validation():
    from app.radar_app import app

    c = TestClient(app)
    assert (
        c.put("/api/v1/radar/settings", json={"phase_boost": {"Phase 3": 0.5}}).status_code == 422
    )
    assert (
        c.put("/api/v1/radar/settings", json={"phase_boost": {"Phase 1": 0.1}}).status_code == 422
    )
    r = c.put("/api/v1/radar/settings", json={"phase_boost": {"Phase 3": 0.2}})
    assert r.status_code == 200 and r.json()["phase_boost"]["Phase 3"] == 0.2


def test_watch_api_roundtrip():
    from app.radar_app import app

    c = TestClient(app)
    assert c.post("/api/v1/radar/watch/bad id!").status_code == 422
    c.post("/api/v1/radar/watch/abc-1?name=ABC")
    items = c.get("/api/v1/radar/watch").json()["items"]
    assert [x["id"] for x in items] == ["abc-1"] and items[0]["name"] == "ABC"
    c.delete("/api/v1/radar/watch/abc-1")
    assert c.get("/api/v1/radar/watch").json()["items"] == []


def test_publication_patent_analog_alerts():
    pub = lambda *urls: {"items": [{"url": u, "title": "T " + u, "journal": "J"} for u in urls]}  # noqa: E731
    prev = snap([cand("a", 50)])
    prev["enrichment"] = {
        "a": {
            "publications": pub("u1"),
            "rospatent": {"n_ru_ea": 1},
            "competitors": {"target": "T1", "n_late": 1, "top": [{"id": "x", "name": "X"}]},
            "mechanisms": [{"target": "T1"}],
        }
    }
    cur = snap([cand("a", 50), cand("b", 20)])
    cur["enrichment"] = {
        "a": {
            "publications": pub("u1", "u2"),
            "rospatent": {"n_ru_ea": 3},
            "competitors": {
                "target": "T1",
                "n_late": 2,
                "top": [{"id": "x", "name": "X"}, {"id": "y", "name": "Y"}],
            },
            "mechanisms": [{"target": "T1"}],
        },
        "b": {"mechanisms": [{"target": "T1"}]},
    }
    out = watch.compute_alerts(prev, cur, ["a"], "d")
    by = {a["id"].split(":")[-1]: a for a in out}
    assert by["pub"]["url"] == "u2" and by["pub"]["kind"] == "publication"
    assert by["patent"]["severity"] == "high" and "было 1, стало 3" in by["patent"]["text"]
    assert by["analog"]["text"].startswith("Y.")
    assert by["radar-analog"]["text"] == "B."


def test_no_knowledge_alerts_when_source_missing():
    prev = snap([cand("a", 50)])
    prev["enrichment"] = {"a": {"publications": None, "rospatent": None}}
    cur = snap([cand("a", 50)])
    cur["enrichment"] = {
        "a": {"publications": {"items": [{"url": "u"}]}, "rospatent": {"n_ru_ea": 2}}
    }
    assert watch.compute_alerts(prev, cur, ["a"], "d") == []


def test_deal_readiness_statuses():
    from app.radar.dossier import deal_readiness

    c = {"sponsors": ["Acme"]}
    score = {"constraints": [], "axes": {}}
    evs = [
        {
            "type": "trial_stopped",
            "details": {"why_stopped": "Business decision"},
            "source": {"url": "s"},
        },
        {"type": "results_posted", "event_date": "2026-11-01", "source": {"url": "r"}},
    ]
    mol = {"rospatent": {"n_ru_ea": 0}, "ru": {"price": {"registered": True, "url": "p"}}}
    r = deal_readiness(c, score, evs, mol, {"entry": "быстрый вход", "route": "синтез"})
    st = {i["key"]: i["status"] for i in r["items"]}
    assert st == {
        "holder": "ok",
        "rights": "unknown",
        "patents": "ok",
        "cmc": "ok",
        "data": "ok",
        "finance": "risk",
        "ru_reg": "risk",
    }
    assert r["ready"] == 4 and r["total"] == 7 and r["verdict"] == "risk"
    stop = {
        "constraints": [{"kind": "stop", "route": "лицензирование", "reason": "нет прав"}],
        "axes": {},
    }
    assert deal_readiness({}, stop, [], None, {})["verdict"] == "stop"


def test_subscribe_keeps_date_and_switches_mode():
    watch.subscribe("a", "A")
    first = watch.subscriptions()[0]
    assert first["mode"] == "all"
    watch.subscribe("a", "", "key")
    again = watch.subscriptions()[0]
    assert (
        again["mode"] == "key" and again["added_at"] == first["added_at"] and again["name"] == "A"
    )
    assert watch.modes() == {"a": "key"}


def test_revisit_new_indication_and_guideline():
    a = cand("a", 50)
    a["conditions"] = ["Prostate Cancer"]
    b = cand("a", 50)
    b["conditions"] = ["Prostate Cancer", "Breast Cancer"]
    prev, cur = snap([a]), snap([b])
    g = {"id": 1, "name": "Рак предстательной железы", "published": "2025-01-01", "url": "g1"}
    prev["enrichment"] = {"a": {"ru": {"guidelines": [g]}}}
    cur["enrichment"] = {
        "a": {
            "ru": {
                "guidelines": [
                    {**g, "published": "2026-12-01"},
                    {
                        "id": 2,
                        "name": "Рак молочной железы",
                        "published": "2026-12-02",
                        "url": "g2",
                    },
                ]
            }
        }
    }
    out = {x["kind"]: x for x in watch.compute_alerts(prev, cur, ["a"], "d", {"a": "key"})}
    assert out["indication"]["text"] == "Breast Cancer." and out["indication"]["severity"] == "high"
    assert out["guideline"]["title"].endswith("новые клинические рекомендации Минздрава")
    assert out["guideline"]["url"] == "g2"


def test_competitor_activity_and_alert():
    a, b = cand("a", 50), cand("b", 30)
    a["conditions"] = b["conditions"] = ["Prostate Cancer"]
    b2 = {**b, "event_ids": ["eb"]}
    ev = {
        "type": "results_posted",
        "phase": "Phase 2",
        "conditions": ["Metastatic Prostate Cancer"],
        "event_date": "2026-12-02",
        "source": {"url": "u"},
    }
    prev, cur = snap([a, b]), snap([a, b2], {"eb": ev})
    act = __import__("app.radar.competitors", fromlist=["x"]).activity(cur, "a")
    assert act["peers"] == 1 and act["items"][0]["event"] == "опубликованы результаты"
    out = watch.compute_alerts(prev, cur, ["a"], "d", {"a": "key"})
    assert [x["kind"] for x in out] == ["competitor"] and out[0]["text"].startswith(
        "B: опубликованы результаты"
    )


def test_intraday_registry_diff():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import watch_check as W

    o = {
        "status": "RECRUITING",
        "why_stopped": None,
        "results": False,
        "phases": ["PHASE2"],
        "enrollment": 100,
        "updated": "a",
    }
    assert W.diff("N", o, o) is None
    assert W.diff("N", o, {**o, "results": True})[0] == "high"
    sev, title, _ = W.diff(
        "N", o, {**o, "status": "TERMINATED", "why_stopped": "Business decision"}
    )
    assert sev == "high" and title.startswith("Финансовый сигнал")
    assert W.diff("N", o, {**o, "status": "ACTIVE_NOT_RECRUITING"})[0] == "medium"
    assert W.diff("N", o, {**o, "enrollment": 150, "updated": "b"})[2] == "N: набор 100 → 150."
