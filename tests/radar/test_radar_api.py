"""API радара на реальном срезе из репозитория (если он есть) и пересчёт рынка."""

import pytest

from app.radar import snapshot


def test_market_endpoint_reproduces_case_example(client):
    r = client.post(
        "/api/v1/radar/market",
        json={
            "years": 1,
            "params": {
                "cohort": 1000,
                "line_biomarker_share": 1,
                "access_share": 0.6,
                "uptake_share": 0.2,
                "duration_months": 6,
                "packs_per_month": 1,
                "net_price_rub": 40000,
                "launch_year": 2028,
                "ramp": [1.0],
            },
        },
    )
    assert r.status_code == 200
    assert r.json()["scenarios"]["base"]["years"][0]["revenue_rub"] == 28_800_000


def test_snapshot_endpoints(client):
    files = sorted(snapshot.DEFAULT_OUT.glob("radar_*.json"))
    if not files:
        pytest.skip("нет сохранённых срезов")
    listing = client.get("/api/v1/radar/snapshots").json()
    assert {x["id"] for x in listing} >= {files[-1].name}
    rel = client.get(f"/api/v1/radar/snapshots/{files[-1].name}").json()
    assert rel["release"] and rel["counts"]["events"] > 0
    cid = rel["release"][0]["id"]
    d = client.get(f"/api/v1/radar/snapshots/{files[-1].name}/candidates/{cid}/dossier").json()
    assert d["sections"]["product_hypothesis"]["action"]
    assert client.get("/api/v1/radar/snapshots/../etc.json").status_code == 404
