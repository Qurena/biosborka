"""Paired real-API chat comparison on frozen company issues and identical questions.

Inputs/outputs contain private company context; keep them outside Git.
The JSON arm is a frozen research baseline, not a production fallback.
"""

import argparse
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from dotenv import load_dotenv

from app.ml.backend import fingerprint
from app.ml.generation import complete_text
from app.ml.settings import LLMSettings
from experiments.followup_json_baseline import build_followup_request as json_request
from experiments.followup_json_baseline import validate_answer
from experiments.followup_text_baseline import build_followup_request, text_response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2, choices=[1, 2])
    args = parser.parse_args()
    load_dotenv(args.env_file, override=False)
    config = LLMSettings()
    if not config.api_key:
        raise ValueError("Set server-side API key")
    model = config.followup_model or config.model
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    args.output.mkdir(parents=True, exist_ok=True)
    jobs = []
    for case in cases:
        kwargs = {key: case[key] for key in ("news_id", "intent")}
        common = (case["snapshot"], case["question"], case["history"], model)
        requests = {
            "json": json_request(*common, **kwargs),
            "text": build_followup_request(*common, **kwargs),
        }
        assert requests["json"]["messages"][1] == requests["text"]["messages"][1]
        for arm, request in requests.items():
            assert not {"max_tokens", "max_completion_tokens"} & request.keys()
            jobs.append((case, arm, request))
    random.Random(20261025).shuffle(jobs)

    def run(job):
        case, arm, request = job
        path = args.output / f"{case['id']}-{arm}.json"
        if path.exists():
            raise ValueError(f"Refusing to overwrite an existing attempt: {path.name}")
        result = {
            "case": case["id"],
            "company": case["company"],
            "role": case["role"],
            "arm": arm,
            "model": model,
            "question": case["question"],
            "context_hash": fingerprint(request["messages"][1]),
            "request": request,
            "history_turns": len(case["history"]),
            "delivered": False,
        }
        started = time.perf_counter()
        try:
            with httpx.Client(
                headers={"Authorization": "Bearer " + config.api_key.get_secret_value()},
                timeout=httpx.Timeout(180, connect=10),
            ) as client:
                raw, usage = complete_text(client, config.base_url, request, None)
            result.update(raw_output=raw, usage=usage, api_seconds=time.perf_counter() - started)
            response = (
                validate_answer(json.loads(raw), case["snapshot"])
                if arm == "json"
                else text_response(raw, case["snapshot"])
            )
            result.update(delivered=True, response=response.model_dump(mode="json"))
        except Exception as error:
            result["error"] = {"type": type(error).__name__, "message": str(error)}
            if hasattr(error, "output"):
                result["raw_output"] = error.output
        result["seconds"] = time.perf_counter() - started
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            json.dumps({k: result[k] for k in ("case", "arm", "delivered", "seconds")}), flush=True
        )
        return result

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run, jobs))
    (args.output / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
