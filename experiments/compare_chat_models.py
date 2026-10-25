"""Paired API chat comparison using frozen issues and the current production prompt.

Keep output inside an ignored private directory: it contains company context.
Each model gets exactly the same request except for its model identifier.
One attempt per cell; failed attempts are retained without hidden retries.
"""

import argparse
import copy
import json
import random
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

from app.ml.backend import fingerprint
from app.ml.followup import build_followup_request, json_response
from app.ml.generation import complete_json
from app.ml.settings import LLMSettings
from experiments.compare_generators import save

MODELS = ["deepseek/deepseek-v4.1-flash", "moonshotai/kimi-k2.6"]


def evaluate(output, ratings_path):
    results = json.loads((output / "results.json").read_text(encoding="utf-8"))
    mapping = json.loads((output / "blind-map.json").read_text(encoding="utf-8"))
    ratings = json.loads(ratings_path.read_text(encoding="utf-8"))
    by_hash = {result["request_hash"]: result for result in results}
    scored = []
    for case in ratings:
        for label, review in case["ratings"].items():
            values = [review[k] for k in ("focus", "actionability", "role", "clarity")]
            if any(type(value) is not int or not 0 <= value <= 5 for value in values):
                raise ValueError("Rubric grades must be integers from 0 to 5")
            result = by_hash[mapping[case["case"] + "/" + label]]
            scored.append(
                {
                    "case": case["case"],
                    "label": label,
                    "model": result["request"]["model"],
                    "utility": sum(values) / 2,
                    "review": review,
                }
            )
    if len(scored) != len(mapping) or len({(r["case"], r["label"]) for r in scored}) != 10:
        raise ValueError("Every blinded answer needs exactly one review")
    summaries = []
    for model in MODELS:
        rows = [r for r in results if r["request"]["model"] == model]
        good = [r for r in rows if r["success"]]
        reviews = [r for r in scored if r["model"] == model]
        summary = {
            "model": model,
            "calls": len(rows),
            "delivered": len(good),
            "mean_utility": statistics.mean(r["utility"] for r in reviews),
            "median_seconds": statistics.median(r["seconds"] for r in good),
            "seconds_range": [min(r["seconds"] for r in good), max(r["seconds"] for r in good)],
            "tokens": {},
        }
        for key in ["prompt_tokens", "completion_tokens", "total_tokens", "reasoning_tokens"]:
            values = [
                r["usage"].get("completion_tokens_details", {}).get(key, 0)
                if key == "reasoning_tokens"
                else r["usage"][key]
                for r in good
            ]
            summary["tokens"][key] = {
                "sum": sum(values),
                "median": statistics.median(values),
                "min": min(values),
                "max": max(values),
            }
        summary["tokens"]["visible_completion_tokens_sum"] = (
            summary["tokens"]["completion_tokens"]["sum"]
            - summary["tokens"]["reasoning_tokens"]["sum"]
        )
        summaries.append(summary)
    result = {"models": summaries, "reviews": scored}
    save(output / "evaluation.json", result)
    print(json.dumps(summaries, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["run", "evaluate"], default="run")
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--ratings", type=Path)
    parser.add_argument("--workers", type=int, choices=[1, 2], default=2)
    args = parser.parse_args()
    if args.phase == "evaluate":
        if args.ratings is None:
            parser.error("--ratings is required for evaluation")
        evaluate(args.output, args.ratings)
        return
    if args.cases is None or args.env_file is None:
        parser.error("--cases and --env-file are required for real API calls")
    if args.output.exists():
        raise ValueError("Use a fresh private output directory")
    load_dotenv(args.env_file, override=True)
    configuration = LLMSettings()
    if not configuration.api_key:
        raise ValueError("Server-side API key required")
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if len(cases) != 5:
        raise ValueError("This comparison requires the same five frozen issues")
    args.output.mkdir(parents=True)
    save(args.output / "cases.json", cases)
    jobs, plan = [], []
    for case in cases:
        snapshot = case["snapshot"]
        requests = [
            build_followup_request(
                snapshot,
                "Что проверить?",
                [],
                model,
                news_id=case["followup_news_id"],
                intent="todo",
            )
            for model in MODELS
        ]
        assert len(snapshot["retrieval"]["items"]) == 5
        comparable = [{k: v for k, v in request.items() if k != "model"} for request in requests]
        assert comparable[0] == comparable[1]
        for request in requests:
            assert not {"max_tokens", "max_completion_tokens"} & request.keys()
            body = json.loads(request["messages"][1]["content"])
            assert len(body["NEWS"]) == 5 and not body["HISTORY"]
            key = fingerprint(request)
            record = {
                "case": case["company"] + "/" + case["role"],
                "company": case["company"],
                "role": case["role"],
                "request": request,
                "request_hash": key,
                "context_hash": fingerprint(comparable[0]),
                "selected_news_id": case["followup_news_id"],
            }
            plan.append(record)
            jobs.append((case, record))
    save(args.output / "plan.json", plan)
    save(
        args.output / "manifest.json",
        {
            "started_at": datetime.now(UTC).isoformat(),
            "source": str(args.cases),
            "source_hash": fingerprint(cases),
            "models": MODELS,
            "cases": 5,
            "calls": 10,
            "attempts_per_cell": 1,
            "timeout_seconds": 180,
            "workers": args.workers,
            "question": "Что проверить?",
            "intent": "todo",
            "history": [],
            "output_token_cap": None,
            "quality_rubric": {
                "focus": "Ответ на вопрос по выбранной новости, без подмены темы",
                "actionability": "Конкретные доступные документы, показатели и действия",
                "role": "Приоритеты CEO/CFO/OWNER и применимость к известному профилю",
                "clarity": "Понятность, обоснованные условия и отсутствие бесполезных повторов",
                "scale": "Каждый критерий 0–5, сумма / 2 = полезность 0–10",
            },
            "decision_rule": (
                "DeepSeek: 5/5 доставлены, средняя полезность не ниже Kimi; "
                "проверить также различия по профилям и сохранение фокуса/роли"
            ),
        },
    )
    random.Random(20261025).shuffle(jobs)

    def run(job):
        case, record = job
        result = copy.deepcopy(record)
        result.update(started_at=datetime.now(UTC).isoformat(), success=False)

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
                timeout=httpx.Timeout(180, connect=10),
                headers={"Authorization": "Bearer " + configuration.api_key.get_secret_value()},
                event_hooks={"response": [capture]},
            ) as client:
                value, usage = complete_json(
                    client, configuration.base_url, result["request"], None
                )
            result.update(raw_output=value, usage=usage)
            answer = json_response(value, case["snapshot"])
            assert answer.company_id == case["company"] and answer.recipient_role == case["role"]
            result.update(response=answer.model_dump(mode="json"), success=True)
        except Exception as error:
            result["error"] = {"type": type(error).__name__, "message": str(error)}
            if hasattr(error, "output"):
                result.update(raw_output=error.output, usage=error.usage)
        result["seconds"] = time.perf_counter() - started
        save(args.output / ("call-" + result["request_hash"] + ".json"), result)
        print(
            json.dumps(
                {
                    "case": result["case"],
                    "model": result["request"]["model"],
                    "success": result["success"],
                    "seconds": result["seconds"],
                }
            ),
            flush=True,
        )
        return result

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run, jobs))
    save(args.output / "results.json", results)

    # Names, timings and usage are intentionally absent from the reading copy.
    rng = random.Random(7142026)
    blind, mapping = [], {}
    for case in cases:
        identity = case["company"] + "/" + case["role"]
        pair = [result for result in results if result["case"] == identity]
        rng.shuffle(pair)
        answers = {}
        for label, result in zip(["A", "B"], pair, strict=True):
            mapping[identity + "/" + label] = result["request_hash"]
            answers[label] = result.get("response", {}).get("answer", "[Ответ не доставлен]")
        snapshot = case["snapshot"]
        focus = next(n for n in snapshot["news"] if n["id"] == case["followup_news_id"])
        selected = next(
            c for c in snapshot["profile"]["companies"] if c["synthetic_u"] == case["company"]
        )
        blind.append(
            {
                "case": identity,
                "company_context": selected,
                "selected_source": focus,
                "question": "Что проверить?",
                "answers": answers,
            }
        )
    save(args.output / "blind-review.json", blind)
    save(args.output / "blind-map.json", mapping)
    print(json.dumps({"calls": len(results), "success": sum(r["success"] for r in results)}))


if __name__ == "__main__":
    main()
