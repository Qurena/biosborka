"""Compare approved API generators on frozen profiles and full retrieval inputs.

Requests and responses contain private data: use an ignored output directory.
The production request builders and validators are used unchanged. Each cell is
one attempt; failed attempts remain visible and are never silently retried.
"""

import argparse
import copy
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

from app.ml.backend import fingerprint
from app.ml.followup import build_followup_request, json_response
from app.ml.generation import build_request, complete_json, validate_draft
from app.ml.settings import MODELS, LLMSettings


def save(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--phase", choices=["generation", "followup"], default="generation")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--model", choices=sorted(MODELS))
    parser.add_argument("--company")
    parser.add_argument("--role")
    parser.add_argument("--timeout-seconds", type=float, default=180)
    parser.add_argument("--attempt", type=int, default=1)
    args = parser.parse_args()
    load_dotenv(args.env_file, override=True)
    configuration = LLMSettings()
    if not configuration.api_key:
        raise ValueError("Missing server-side API key")
    rows = json.loads(args.cohort.read_text(encoding="utf-8"))
    args.output.mkdir(parents=True, exist_ok=True)
    models = [args.model] if args.model else sorted(MODELS)
    jobs = []
    for row in rows:
        if args.company and row["company"] != args.company:
            continue
        if args.role and row["role"] != args.role:
            continue
        if args.phase == "followup" and row["company"] not in {"U_57706", "U_8318"}:
            continue
        for model in models:
            snapshot = copy.deepcopy(row["snapshot"])
            focus = None
            if args.phase == "generation":
                request = build_request(
                    snapshot["profile"], snapshot["retrieval"], snapshot["news"], model
                )
            else:
                # Fixed, real saved issue for every model, so prior model quality
                # cannot change the task. Retrieval never uses this question.
                cards = snapshot["digest"]["cards"]
                focus = cards[0]["news_id"]
                request = build_followup_request(
                    snapshot, "Что проверить?", [], model, news_id=focus, intent="todo"
                )
            assert not {"max_tokens", "max_completion_tokens"} & request.keys()
            comparable = {key: value for key, value in request.items() if key != "model"}
            jobs.append((row, snapshot, request, fingerprint(comparable), focus))

    def run(job):
        row, snapshot, request, input_hash, focus = job
        key = fingerprint(request)
        suffix = "" if args.attempt == 1 else f"-attempt{args.attempt}"
        destination = args.output / f"{args.phase}-{key}{suffix}.json"
        if destination.exists():
            existing = json.loads(destination.read_text(encoding="utf-8"))
            assert existing["request"] == request
            return existing
        result = {
            "phase": args.phase,
            "company": row["company"],
            "role": row["role"],
            "model": request["model"],
            "input_hash_without_model": input_hash,
            "request_hash": key,
            "request": request,
            "selected_news_id": focus,
            "started_at": datetime.now(UTC).isoformat(),
            "concurrency": args.workers,
            "timeout_seconds": args.timeout_seconds,
            "attempt": args.attempt,
        }

        def capture(response):
            response.read()
            result["http_status"] = response.status_code
            try:
                result["provider_response"] = response.json()
            except ValueError:
                result["provider_response_text"] = response.text

        started = time.perf_counter()
        try:
            with httpx.Client(
                headers={"Authorization": f"Bearer {configuration.api_key.get_secret_value()}"},
                timeout=httpx.Timeout(args.timeout_seconds, connect=10),
                event_hooks={"response": [capture]},
            ) as client:
                value, usage = complete_json(client, configuration.base_url, request, None)
            result.update(raw_output=value, usage=usage)
            if args.phase == "generation":
                result["validated"] = validate_draft(
                    value, snapshot["profile"], snapshot["retrieval"], snapshot["news"]
                )
            else:
                result["validated"] = json_response(value, snapshot).model_dump(mode="json")
            result["output_format"] = "json"
            result["success"] = True
        except Exception as error:
            result["success"] = False
            result["error"] = {"type": type(error).__name__, "message": str(error)}
            if hasattr(error, "output"):
                result["raw_output"] = error.output
                result["usage"] = error.usage
        result["seconds"] = time.perf_counter() - started
        save(destination, result)
        print(
            json.dumps(
                {
                    key: result[key]
                    for key in ("phase", "company", "role", "model", "success", "seconds")
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return result

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run, jobs))
    suffix = "" if args.attempt == 1 else f"-attempt{args.attempt}"
    save(args.output / f"{args.phase}{suffix}-results.json", results)
    print(json.dumps({"completed": len(results), "successful": sum(r["success"] for r in results)}))


if __name__ == "__main__":
    main()
