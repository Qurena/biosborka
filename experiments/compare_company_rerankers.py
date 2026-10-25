"""Compare native rerankers on saved company snapshots, with no invented questions.

Inputs and outputs contain private profiles/news and belong outside Git.
Run retrieval separately from generation to keep the comparison reproducible.
"""

import argparse
import copy
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from app.ml.pipeline import release_memory
from app.ml.reranker import RERANKER_KEYS, make_scorer, rerank
from app.ml.score_cache import CachedScorer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--models-dir", type=Path, default=Path("data/models"))
    parser.add_argument("--cache-dir", type=Path, default=Path("data/ml-index/reranker-scores"))
    parser.add_argument("--model", choices=["none", *RERANKER_KEYS], required=True)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument(
        "--query-mode", choices=["activity", "business", "facts"], default="activity"
    )
    parser.add_argument(
        "--generate", action="store_true", help="Call the same allowed API generator"
    )
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Choose a new output path")
    cohort = json.loads(args.cohort.read_text(encoding="utf-8"))
    scorer = (
        CachedScorer(
            make_scorer(args.models_dir, args.model, args.device, args.query_mode), args.cache_dir
        )
        if args.model != "none"
        else None
    )
    results = []
    for row in cohort:
        snapshot = copy.deepcopy(row["snapshot"])
        started = time.perf_counter()
        if scorer is not None:
            snapshot["retrieval"] = rerank(
                snapshot["profile"], snapshot["retrieval"], snapshot["news"], scorer
            )
        retrieval_seconds = time.perf_counter() - started
        if args.generate:
            from app.ml.generation import generate

            snapshot["digest"] = generate(
                snapshot["profile"], snapshot["retrieval"], snapshot["news"]
            )
        snapshot["generated_at"] = datetime.now(UTC).isoformat()
        result = {
            **row,
            "snapshot": snapshot,
            "retrieval_seconds": retrieval_seconds,
            "total_seconds": time.perf_counter() - started,
        }
        results.append(result)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        titles = {n["id"]: n["title"] for n in snapshot["news"]}
        print(
            json.dumps(
                {
                    "model": args.model,
                    "company": row["company"],
                    "role": row["role"],
                    "seconds": result["retrieval_seconds"],
                    "top5": [titles[c["news_id"]] for c in snapshot["retrieval"]["items"]],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        release_memory(args.device)


if __name__ == "__main__":
    main()
