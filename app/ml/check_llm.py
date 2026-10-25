"""Check the configured API without sending company data or generating paid text."""

import argparse
import json
from pathlib import Path

import httpx
from dotenv import load_dotenv

from app.ml.settings import LLMSettings


def check_endpoint(configuration, client):
    if not configuration.api_key or not configuration.api_key.get_secret_value().strip():
        return {"status": "not_configured", "reason": "MISSING_API_KEY"}
    try:
        response = client.get(
            configuration.base_url + "/models",
            headers={"Authorization": "Bearer " + configuration.api_key.get_secret_value()},
        )
    except httpx.HTTPError:
        return {"status": "unavailable", "reason": "NETWORK_ERROR"}
    if response.status_code != 200:
        return {
            "status": "unavailable",
            "reason": "API_HTTP_ERROR",
            "http_status": response.status_code,
        }
    try:
        identifiers = {item["id"] for item in response.json()["data"]}
    except (ValueError, KeyError, TypeError):
        return {"status": "unavailable", "reason": "INVALID_MODEL_CATALOG"}
    required = {configuration.model, configuration.followup_model or configuration.model}
    present = required <= identifiers
    return {
        "status": "ready" if present else "unavailable",
        "reason": None if present else "MODEL_NOT_AVAILABLE",
        "model": configuration.model,
        "followup_model": configuration.followup_model or configuration.model,
        "missing_models": sorted(required - identifiers),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    load_dotenv(args.env_file, override=False)
    with httpx.Client(timeout=httpx.Timeout(15, connect=10)) as client:
        result = check_endpoint(LLMSettings(), client)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["status"] == "ready" else 1)


if __name__ == "__main__":
    main()
