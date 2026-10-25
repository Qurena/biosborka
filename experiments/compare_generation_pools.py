"""Paired prompt ablation and cosine pool sizes, with production delivery/chat."""

import argparse
import copy
import json
import shutil
from pathlib import Path

from app.ml.backend import fingerprint
from app.ml.generation import build_request
from app.ml.selection import finalize_selection, generation_pool
from experiments.compare_selection_methods import (
    GENERATOR,
    case_identity,
    completed_digest,
    run_phase,
    save,
)
from experiments.followup_prompt_scope_baseline import LENSES as BASELINE_LENSES
from experiments.followup_prompt_scope_baseline import SOURCE_SCOPE_RULES as BASELINE_SCOPE
from experiments.generation_prompt_baseline import SYSTEM as BASELINE_SYSTEM

VARIANTS = {
    "cosine15_explore": (15, "cosine", "explore"),
    "cosine30_explore": (30, "cosine", "explore"),
    "cosine50_explore": (50, "cosine", "explore"),
    "rerank30_explore": (30, "reranker", "explore"),
    "cosine30_baseline": (30, "cosine", "baseline"),
}


def prepare(args):
    if (args.output / "cases.json").exists():
        raise ValueError("Use a new experiment directory")
    args.output.mkdir(parents=True, exist_ok=True)
    baseline_path = args.output / "baseline-prompts.json"
    if not baseline_path.exists():
        save(
            baseline_path,
            {"system": BASELINE_SYSTEM, "scope": BASELINE_SCOPE, "lenses": BASELINE_LENSES},
        )
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    source = json.loads(args.source.read_text(encoding="utf-8"))
    rows = [c for c in source if c["method"] == "mixedbread_business_cpu"]
    if len(rows) != 5:
        raise ValueError("Five fixed profiles required")
    cases, plan = [], {}
    for method, (count, order, prompt) in VARIANTS.items():
        for row in rows:
            case = copy.deepcopy(row)
            case["method"] = method
            case["original_retrieval"] = copy.deepcopy(case["snapshot"]["retrieval"])
            s = case["snapshot"]
            s.pop("digest", None)
            s["retrieval"] = generation_pool(s["retrieval"], count, order)
            request = build_request(s["profile"], s["retrieval"], s["news"], GENERATOR)
            if prompt == "baseline":
                request["messages"][0]["content"] = "\n".join(
                    [baseline["system"], baseline["scope"], baseline["lenses"][case["role"]]]
                )
            plan[case_identity(case)] = request
            cases.append(case)
    save(args.output / "cases.json", cases)
    save(args.output / "generation-plan.json", plan)
    save(
        args.output / "manifest.json",
        {
            "variants": VARIANTS,
            "profiles": len(rows),
            "cells": len(cases),
            "source_corpus_hash": fingerprint(rows[0]["snapshot"]["news"]),
            "full_text": True,
            "no_output_token_cap": True,
            "transport_timeout_seconds": args.timeout_seconds,
        },
    )
    print(json.dumps({"cells": len(cases), "variants": list(VARIANTS)}))


def prepare_chat(args):
    folder = args.output / "chat"
    folder.mkdir(exist_ok=True)
    source = json.loads((args.output / "cases.json").read_text(encoding="utf-8"))
    plan = json.loads((args.output / "generation-plan.json").read_text(encoding="utf-8"))
    cases = []
    for case in source:
        if not args.method or case["method"] not in args.method:
            continue
        request = plan[case_identity(case)]
        path = args.output / ("generation-" + fingerprint(request) + ".json")
        generated = json.loads(path.read_text(encoding="utf-8"))
        if not generated["success"]:
            continue
        case = copy.deepcopy(case)
        s = case["snapshot"]
        digest = completed_digest(case, generated)
        s["retrieval"] = finalize_selection(
            s["profile"], case["original_retrieval"], s["retrieval"], s["news"], digest
        )
        s["digest"] = digest
        old_ids = {row["news_id"] for row in case["original_retrieval"]["items"]}
        case["followup_news_id"] = next(
            (card["news_id"] for card in digest["cards"] if card["news_id"] not in old_ids),
            digest["cards"][0]["news_id"] if digest["cards"] else None,
        )
        cases.append(case)
        shutil.copyfile(path, folder / path.name)
    save(folder / "cases.json", cases)
    save(folder / "generation-plan.json", plan)
    args.output = folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["prepare", "generation", "followup"], required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout-seconds", type=float, default=180)
    parser.add_argument("--method", action="append", choices=list(VARIANTS))
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args)
    else:
        if args.phase == "followup":
            prepare_chat(args)
        run_phase(args)


if __name__ == "__main__":
    main()
