"""Compare frozen full-corpus selectors with the current production LLM prompts.

All inputs, requests, provider responses and evaluations belong in an ignored
private directory. No live issue or production selection configuration is changed.
Identical full requests share one API call, including across selector variants.
"""

import argparse
import copy
import json
import math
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
from app.ml.generation import build_request, complete_json, validate_draft
from app.ml.settings import LLMSettings

GENERATOR = "deepseek/deepseek-v4.1-flash"
CHAT = "moonshotai/kimi-k2.6"
SOURCES = {
    "cosine": "none.json",
    "qwen06_activity": "reranker06.json",
    "qwen4_activity": "reranker4b.json",
    "qwen4_business": "reranker4b-business.json",
    "bge_activity": "bge_m3.json",
    "mixedbread_activity": "mxbai_base.json",
    "mixedbread_business_cpu": "mxbai_base-business-cpu.json",
}


def save(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def reciprocal_rank_fusion(rankings, k=60):
    """Full permutations; k=60 follows Cormack et al. SIGIR 2009, no fitting."""
    if not rankings or k <= 0:
        raise ValueError("Nonempty rankings and a positive constant required")
    universe = set(rankings[0])
    if any(len(r) != len(universe) or set(r) != universe for r in rankings):
        raise ValueError("Every input must rank each corpus document exactly once")
    scores = dict.fromkeys(universe, 0.0)
    for ranking in rankings:
        for rank, identifier in enumerate(ranking, 1):
            scores[identifier] += 1 / (k + rank)
    return sorted(scores, key=lambda identifier: (-scores[identifier], identifier)), scores


def prepare(source, output):
    output.mkdir(parents=True, exist_ok=False)
    loaded = {
        method: json.loads((source / filename).read_text(encoding="utf-8"))
        for method, filename in SOURCES.items()
    }
    identities = [(r["company"], r["role"]) for r in loaded["cosine"]]
    if len(identities) != len(set(identities)):
        raise ValueError("Duplicate profile")
    cases = []
    corpus_hash = None
    for method, rows in loaded.items():
        if [(r["company"], r["role"]) for r in rows] != identities:
            raise ValueError("Profile order differs between methods")
        for baseline, row in zip(loaded["cosine"], rows, strict=True):
            snapshot = copy.deepcopy(row["snapshot"])
            snapshot.pop("digest", None)
            retrieval = snapshot["retrieval"]
            identifiers = [n["id"] for n in snapshot["news"]]
            candidates = [n["news_id"] for n in retrieval["candidates"]]
            current_hash = fingerprint(snapshot["news"])
            corpus_hash = corpus_hash or current_hash
            if current_hash != corpus_hash:
                raise ValueError("Corpus or article text changed between cells")
            if (
                snapshot["profile"] != baseline["snapshot"]["profile"]
                or len(candidates) != len(set(candidates))
                or set(candidates) != set(identifiers)
                or len(retrieval["items"]) != 5
            ):
                raise ValueError("Profile mismatch or incomplete ranking")
            cases.append(
                {
                    "method": method,
                    "company": row["company"],
                    "role": row["role"],
                    "snapshot": snapshot,
                }
            )
    for company, role in identities:
        pair = [
            next(c for c in cases if (c["method"], c["company"], c["role"]) == (m, company, role))
            for m in ("cosine", "mixedbread_business_cpu")
        ]
        orders = [[c["news_id"] for c in r["snapshot"]["retrieval"]["candidates"]] for r in pair]
        ranking, scores = reciprocal_rank_fusion(orders)
        snapshot = copy.deepcopy(pair[1]["snapshot"])
        retrieval = snapshot["retrieval"]
        by_id = {c["news_id"]: c for c in retrieval["candidates"]}
        retrieval["candidates"] = [
            {**by_id[identifier], "rank": rank, "fusion_score": scores[identifier]}
            for rank, identifier in enumerate(ranking, 1)
        ]
        retrieval["items"] = retrieval["candidates"][:5]
        retrieval["ranking_method"] = "rrf_cosine_mixedbread_business"
        retrieval["fusion"] = {"constant": 60, "inputs": [p["method"] for p in pair]}
        cases.append(
            {
                "method": "rrf_cosine_mixedbread",
                "company": company,
                "role": role,
                "snapshot": snapshot,
            }
        )
    save(output / "cases.json", cases)
    freeze_generation_plan(output, cases)
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "corpus_hash": corpus_hash,
        "news_count": len(cases[0]["snapshot"]["news"]),
        "sources": {
            m: {"file": str(source / f), "hash": fingerprint(loaded[m])} for m, f in SOURCES.items()
        },
        "cells": len(cases),
        "generator": GENERATOR,
        "followup_model": CHAT,
        "generation_requests": len({fingerprint(generation_request(c)) for c in cases}),
        "retrieval_recomputed": False,
        "full_text": True,
        "output_token_cap": None,
        "rrf_reference": "https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf",
    }
    save(output / "manifest.json", manifest)
    print(json.dumps({k: manifest[k] for k in ("cells", "news_count", "generation_requests")}))


def generation_request(case):
    s = case["snapshot"]
    return build_request(s["profile"], s["retrieval"], s["news"], GENERATOR)


def case_identity(case):
    return "/".join(case[k] for k in ("method", "company", "role"))


def freeze_generation_plan(output, cases):
    """Save exact prompts so later production prompt changes cannot alter a replay."""
    requests = {case_identity(c): generation_request(c) for c in cases}
    save(output / "generation-plan.json", requests)
    return requests


def completed_digest(case, result):
    """Same delivery contract as generation.generate; no semantic review added."""
    return {
        "cards": result["validated"]["cards"],
        "generation_status": "completed",
        "interpretation_level": "sector_context_with_conditional_company_scenarios",
        "verification": {
            "method": "source_and_reference_validation",
            "independent_validation": False,
        },
        "profile_hash": case["snapshot"]["profile"]["profile_hash"],
        "recipient_role": case["role"],
        "model": GENERATOR,
        "request_hash": result["request_hash"],
        "ai_generated": True,
        "bank_position": {"status": "unavailable", "text": None, "evidence": []},
        "disclaimer": "Аналитика не является инвестиционной рекомендацией.",
    }


def run_phase(args):
    load_dotenv(args.env_file, override=True)
    configuration = LLMSettings()
    timeout = getattr(args, "timeout_seconds", 360)
    if not configuration.api_key:
        raise ValueError("Server-side API key required")
    cases = json.loads((args.output / "cases.json").read_text(encoding="utf-8"))
    plan = json.loads((args.output / "generation-plan.json").read_text(encoding="utf-8"))
    jobs = {}
    cells = []
    for case in cases:
        if args.method and case["method"] not in args.method:
            continue
        request = plan[case_identity(case)]
        focus = None
        if args.phase == "followup":
            generated = args.output / ("generation-" + fingerprint(request) + ".json")
            if not generated.exists():
                continue
            result = json.loads(generated.read_text(encoding="utf-8"))
            if not result["success"] or not result["validated"]["cards"]:
                continue
            case = copy.deepcopy(case)
            case["snapshot"]["digest"] = completed_digest(case, result)
            focus = case.get("followup_news_id", result["validated"]["cards"][0]["news_id"])
            request = build_followup_request(
                case["snapshot"], "Что проверить?", [], CHAT, news_id=focus, intent="todo"
            )
        assert not {"max_tokens", "max_completion_tokens"} & request.keys()
        key = fingerprint(request)
        jobs.setdefault(key, (case, request, focus))
        cells.append({k: case[k] for k in ("method", "company", "role")} | {"request_hash": key})
    todo = list(jobs.items())
    random.Random(20261025).shuffle(todo)

    def run(job):
        key, (case, request, focus) = job
        destination = args.output / f"{args.phase}-{key}.json"
        if destination.exists():
            existing = json.loads(destination.read_text(encoding="utf-8"))
            if existing["request"] != request:
                raise ValueError("Cache/request mismatch")
            return existing
        result = {
            "phase": args.phase,
            "request_hash": key,
            "request": request,
            "company": case["company"],
            "role": case["role"],
            "method": case["method"],
            "selected_news_id": focus,
            "started_at": datetime.now(UTC).isoformat(),
            "concurrency": args.workers,
            "timeout_seconds": timeout,
            "attempt": 1,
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
                timeout=httpx.Timeout(timeout, connect=10),
                event_hooks={"response": [capture]},
            ) as client:
                value, usage = complete_json(client, configuration.base_url, request, None)
            result.update(raw_output=value, usage=usage)
            s = case["snapshot"]
            result["validated"] = (
                validate_draft(value, s["profile"], s["retrieval"], s["news"])
                if args.phase == "generation"
                else json_response(value, s).model_dump(mode="json")
            )
            result["success"] = True
        except Exception as error:
            result.update(
                success=False, error={"type": type(error).__name__, "message": str(error)}
            )
            if hasattr(error, "output"):
                result.update(raw_output=error.output, usage=error.usage)
        result["seconds"] = time.perf_counter() - started
        save(destination, result)
        print(
            json.dumps(
                {k: result[k] for k in ("phase", "company", "role", "method", "success", "seconds")}
            ),
            flush=True,
        )
        return result

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run, todo))
    by_hash = {r["request_hash"]: r for r in results}
    save(
        args.output / f"{args.phase}-cells.json",
        [{**c, "success": by_hash[c["request_hash"]]["success"]} for c in cells],
    )
    print(
        json.dumps(
            {
                "cells": len(cells),
                "unique_calls": len(results),
                "successful_calls": sum(r["success"] for r in results),
            }
        )
    )


def evaluate(output, judgments_path, reviews_path):
    """Pooled relevance is separate from manual reading of generated answers."""
    cases = json.loads((output / "cases.json").read_text(encoding="utf-8"))
    plan = json.loads((output / "generation-plan.json").read_text(encoding="utf-8"))
    judgments = json.loads(judgments_path.read_text(encoding="utf-8"))
    annotations = {
        p["company"]: {j["news_id"]: j for j in p["judgments"]} for p in judgments["profiles"]
    }
    reviews = json.loads(reviews_path.read_text(encoding="utf-8")) if reviews_path else {}
    cells = []
    for case in cases:
        selected = [x["news_id"] for x in case["snapshot"]["retrieval"]["items"]]
        labels = annotations[case["company"]]
        grades = [labels[i]["grade"] for i in selected]
        if any(g not in (0, 1, 2) for g in grades):
            raise ValueError("Unknown relevance grade")

        def dcg(values):
            return sum((2**g - 1) / math.log2(rank + 2) for rank, g in enumerate(values))

        ideal = dcg(sorted([j["grade"] for j in labels.values()], reverse=True)[:5])
        key = fingerprint(plan[case_identity(case)])
        destination = output / f"generation-{key}.json"
        generated = json.loads(destination.read_text(encoding="utf-8"))
        cards = generated.get("validated", {}).get("cards", [])
        cell = {k: case[k] for k in ("method", "company", "role")}
        cell.update(
            grades=grades,
            plausible_precision=sum(g > 0 for g in grades) / 5,
            strong_precision=grades.count(2) / 5,
            pooled_ndcg=dcg(grades) / ideal if ideal else None,
            useful_event_families=len(
                {labels[i]["event_family"] for i in selected if labels[i]["grade"] > 0}
            ),
            request_hash=key,
            success=generated["success"],
            seconds=generated["seconds"],
            cards=len(cards),
            cards_from_zero_grade=sum(labels[c["news_id"]]["grade"] == 0 for c in cards),
            manual_review=reviews.get(key),
        )
        cells.append(cell)
    methods = []
    for method in dict.fromkeys(c["method"] for c in cells):
        rows = [c for c in cells if c["method"] == method]
        companies = list({r["company"]: r for r in rows}.values())
        rated = [r["manual_review"]["quality"] for r in rows if r["manual_review"]]
        methods.append(
            {
                "method": method,
                "unique_companies": len(companies),
                "profiles": len(rows),
                "pooled_ndcg": statistics.mean(r["pooled_ndcg"] for r in companies),
                "plausible_precision": statistics.mean(r["plausible_precision"] for r in companies),
                "strong_precision": statistics.mean(r["strong_precision"] for r in companies),
                "useful_event_families": statistics.mean(
                    r["useful_event_families"] for r in companies
                ),
                "successful_generations": sum(r["success"] for r in rows),
                "median_generation_seconds": statistics.median(r["seconds"] for r in rows),
                "cards": sum(r["cards"] for r in rows),
                "cards_from_zero_grade": sum(r["cards_from_zero_grade"] for r in rows),
                "manual_quality_mean": statistics.mean(rated) if rated else None,
                "manual_rated_profiles": len(rated),
            }
        )
    save(output / "evaluation.json", {"methods": methods, "cells": cells})
    print(json.dumps(methods, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--phase", choices=["prepare", "generation", "followup", "evaluate"], required=True
    )
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--method", action="append")
    parser.add_argument("--workers", type=int, choices=range(1, 4), default=2)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args.source, args.output)
    elif args.phase == "evaluate":
        evaluate(args.output, args.judgments, args.reviews)
    else:
        run_phase(args)


if __name__ == "__main__":
    main()
