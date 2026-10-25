"""Paired cosine/Mixedbread ablation on frozen production profiles and news."""

import argparse
import copy
import json
import shutil
import time
from pathlib import Path

from app.ml.backend import fingerprint
from app.ml.generation import build_request, validate_draft
from app.ml.selection import finalize_selection, generation_pool
from experiments import compare_selection_methods as comparison

VARIANTS = {"cosine30": ("none", "cosine"), "mixedbread30": ("mxbai_base", "reranker")}


def prepare(args):
    args.output.mkdir(parents=True, exist_ok=False)
    issues = json.loads(args.source.read_text(encoding="utf-8"))["issues"]
    cases, plan = [], {}
    for issue in issues:
        original = issue["private_snapshot"]
        for method, (_, order) in VARIANTS.items():
            snapshot = copy.deepcopy(original)
            snapshot.pop("digest", None)
            snapshot["retrieval"] = generation_pool(original["retrieval"], 30, order)
            case = {
                "method": method,
                "company": issue["company_id"],
                "role": issue["recipient_role"],
                "snapshot": snapshot,
            }
            cases.append(case)
            plan[comparison.case_identity(case)] = build_request(
                snapshot["profile"], snapshot["retrieval"], snapshot["news"], comparison.GENERATOR
            )
    for issue in issues:
        pair = [
            c
            for c in cases
            if c["company"] == issue["company_id"] and c["role"] == issue["recipient_role"]
        ]
        bodies = [
            json.loads(plan[comparison.case_identity(c)]["messages"][1]["content"]) for c in pair
        ]
        for body in bodies:
            body["NEWS"].sort(key=lambda article: article["id"])
        assert bodies[0] == bodies[1], "Only article order may differ between arms"
    comparison.save(args.output / "cases.json", cases)
    comparison.save(args.output / "generation-plan.json", plan)
    comparison.save(
        args.output / "protocol.json",
        {
            "variants": VARIANTS,
            "profiles": len(issues),
            "generation_calls": len(cases),
            "generator": comparison.GENERATOR,
            "followup_model": comparison.GENERATOR,
            "same_articles_and_prompt": True,
            "output_token_cap": None,
            "one_attempt_per_cell": True,
            "timeout_seconds": args.timeout_seconds,
            "quality": (
                "Assistant subjective 1-10: relevance, evidence, role, actionable checks; "
                "not human ground truth"
            ),
            "timing": (
                "CPU preprocessing and fresh API wall time measured separately; "
                "their sums exclude queueing"
            ),
            "corpus_hashes": sorted({fingerprint(i["private_snapshot"]["news"]) for i in issues}),
        },
    )
    print(json.dumps({"profiles": len(issues), "generation_cells": len(cases)}))


def cpu(args):
    from app.ml.pipeline import run_pipeline
    from app.ml.settings import PipelineSettings

    cases = json.loads((args.output / "cases.json").read_text(encoding="utf-8"))
    results = []
    # Each arm starts with an empty cache, then shares it across its five profiles.
    for temperature in ("cold_sequence", "warm"):
        for index in range(0, len(cases), 2):
            pair = cases[index : index + 2]
            if (index // 2) % 2:
                pair.reverse()
            for case in pair:
                cache = args.output / "cpu-cache" / case["method"]
                reranker, order = VARIANTS[case["method"]]
                options = PipelineSettings(
                    models_dir=args.models_dir,
                    cache_dir=cache,
                    device="cpu",
                    reranker=reranker,
                    reranker_query_mode="business",
                    generate=False,
                    candidate_count=30,
                    generation_candidate_count=30,
                    generation_candidate_order=order,
                    cache_only=False,
                )
                snapshot = case["snapshot"]
                started = time.perf_counter()
                result = run_pipeline(snapshot["profile"], snapshot["news"], options)
                pool = generation_pool(result["retrieval"], 30, order)
                seconds = time.perf_counter() - started
                request = build_request(
                    result["profile"], pool, result["news"], comparison.GENERATOR
                )
                expected = build_request(
                    snapshot["profile"],
                    snapshot["retrieval"],
                    snapshot["news"],
                    comparison.GENERATOR,
                )
                assert request == expected, "Measured CPU path differs from the API experiment"
                measurement = {
                    "company": case["company"],
                    "role": case["role"],
                    "method": case["method"],
                    "temperature": temperature,
                    "seconds": seconds,
                    "encoding_runtime": result["encoding_runtime"],
                    "reranker": result["retrieval"].get("reranker"),
                    "request_hash": fingerprint(request),
                }
                results.append(measurement)
                comparison.save(args.output / "cpu-measurements.json", results)
                print(
                    json.dumps(
                        {
                            k: measurement[k]
                            for k in ("company", "role", "method", "temperature", "seconds")
                        }
                    ),
                    flush=True,
                )


def prepare_chat(args):
    folder = args.output / "chat"
    folder.mkdir(exist_ok=False)
    cases = json.loads((args.output / "cases.json").read_text(encoding="utf-8"))
    plan = json.loads((args.output / "generation-plan.json").read_text(encoding="utf-8"))
    ready = []
    for case in cases:
        request = plan[comparison.case_identity(case)]
        generated = args.output / ("generation-" + fingerprint(request) + ".json")
        result = json.loads(generated.read_text(encoding="utf-8"))
        if not result["success"] or not result["validated"]["cards"]:
            continue
        case = copy.deepcopy(case)
        snapshot = case["snapshot"]
        digest = comparison.completed_digest(case, result)
        snapshot["retrieval"] = finalize_selection(
            snapshot["profile"],
            snapshot["retrieval"],
            snapshot["retrieval"],
            snapshot["news"],
            digest,
        )
        snapshot["digest"] = digest
        case["followup_news_id"] = digest["cards"][0]["news_id"]
        ready.append(case)
        shutil.copyfile(generated, folder / generated.name)
    comparison.save(folder / "cases.json", ready)
    comparison.save(folder / "generation-plan.json", plan)
    args.output = folder


def revalidate(args):
    """Keep the original run immutable when testing a validator-only repair."""
    folder = args.output / "validated"
    folder.mkdir(exist_ok=False)
    cases = json.loads((args.output / "cases.json").read_text(encoding="utf-8"))
    plan = json.loads((args.output / "generation-plan.json").read_text(encoding="utf-8"))
    for case in cases:
        request = plan[comparison.case_identity(case)]
        filename = "generation-" + fingerprint(request) + ".json"
        result = json.loads((args.output / filename).read_text(encoding="utf-8"))
        result["original_success"] = result["success"]
        result["validator_revalidation"] = True
        snapshot = case["snapshot"]
        if "raw_output" in result:
            try:
                result["validated"] = validate_draft(
                    result["raw_output"],
                    snapshot["profile"],
                    snapshot["retrieval"],
                    snapshot["news"],
                )
                result["success"] = True
            except ValueError as error:
                result["success"] = False
                result["revalidation_error"] = str(error)
        comparison.save(folder / filename, result)
    comparison.save(folder / "cases.json", cases)
    comparison.save(folder / "generation-plan.json", plan)
    print(json.dumps({"revalidated_cells": len(cases), "original_results_preserved": True}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--phase", choices=("prepare", "generation", "cpu", "followup", "revalidate"), required=True
    )
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--models-dir", type=Path, default=Path("data/models"))
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout-seconds", type=float, default=180)
    parser.add_argument("--method", action="append", choices=list(VARIANTS))
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args)
    elif args.phase == "cpu":
        cpu(args)
    elif args.phase == "revalidate":
        revalidate(args)
    else:
        comparison.CHAT = comparison.GENERATOR
        if args.phase == "followup":
            prepare_chat(args)
        comparison.run_phase(args)


if __name__ == "__main__":
    main()
