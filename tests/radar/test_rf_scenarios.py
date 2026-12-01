from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.radar_app import app

VERSION = "bomedemstat-pv-rf-v1"
B = "radar_2026-10-01_2026-11-28_r2.json"
A = "radar_2026-10-01_2026-10-31_r2.json"


def test_bomedemstat_scenario_is_explicit_and_does_not_edit_archived_dossier():
    raw = Path(__file__).resolve().parents[2] / "snapshots" / B
    before = raw.read_bytes()
    endpoint = f"/api/v1/radar/snapshots/{B}/candidates/bomedemstat"
    with TestClient(app) as client:
        dossier = client.get(f"{endpoint}/dossier").json()
        assert dossier["sections"]["rf_demand_monthly"] is None
        assert dossier["rf_scenario"]["id"] == VERSION
        assert dossier["rf_scenario"]["anchor_trial"] == "NCT07722611"
        default = client.post(f"{endpoint}/recalc", json={}).json()
        assert default["status"] == "insufficient_data" and default["demand_profile"] is None
        assert default["available_models"][0]["id"] == VERSION
        result = client.post(f"{endpoint}/recalc", json={"model_version": VERSION}).json()
        assert result["parameter_basis"] == "separate_model"
        assert result["demand_profile"] == result["demand_scenarios"]["base"]
        assert result["demand_profile"]["annual_new_entries"] == pytest.approx(72.72)
        assert result["model"]["unit_label"].startswith("Условная упаковка")
        assert client.post(f"{endpoint}/recalc", json={"model_version": "other"}).status_code == 404
        assert (
            client.post(
                f"{endpoint}/recalc", json={"model_version": VERSION, "mode": "training"}
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/radar/snapshots/{A}/candidates/bomedemstat/recalc",
                json={"model_version": VERSION},
            ).status_code
            == 404
        )
    assert raw.read_bytes() == before


def test_bomedemstat_base_volume_and_price_sensitivity_use_original_demand_formula():
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/radar/snapshots/{B}/candidates/bomedemstat/recalc",
            json={"model_version": VERSION},
        ).json()
        base = response["demand_profile"]
        demand = "/api/v1/radar/demand"
        result = client.post(demand, json={"inputs": base}).json()
        assert result["years"][0]["new"] == pytest.approx(7.272)
        assert result["years"][0]["patient_months"] == pytest.approx(43.632)
        assert result["years"][0]["packs"] is None
        assert result["conventional"][0]["revenue_rub"] == pytest.approx(1_745_280)
        doubled = client.post(
            demand, json={"inputs": {**base, "conventional_price_per_patient_month": 80000}}
        ).json()
        assert doubled["conventional"][0]["revenue_rub"] == pytest.approx(3_490_560)
        values = [
            client.post(demand, json={"inputs": response["demand_scenarios"][key]}).json()
            for key in ("low", "base", "high")
        ]
        revenues = [v["conventional"][0]["revenue_rub"] for v in values]
        assert revenues == sorted(revenues)
