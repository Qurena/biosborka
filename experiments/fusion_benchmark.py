"""Fixed equal-weight rank fusion of saved runs; never mix raw model cosine scales."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from experiments.evaluate_retrieval import evaluate
from experiments.retrieval import ranked, read_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--component",
        nargs=3,
        action="append",
        required=True,
        metavar=("RUN_DIRECTORY", "MODEL", "VARIANT"),
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, default=Path("data/rag-experiments/corpus.json"))
    parser.add_argument(
        "--judgments", type=Path, default=Path("experiments/retrieval_judgments.json")
    )
    args = parser.parse_args()
    if len(args.component) < 2 or len({tuple(c) for c in args.component}) != len(args.component):
        parser.error("At least two distinct components are required")
    labels, corpus = read_json(args.judgments), read_json(args.corpus)
    fused = np.zeros((len(labels["profiles"]), len(corpus)))
    fingerprint = None
    components = []
    for folder, model, variant in args.component:
        root = Path(folder)
        run = read_json(root / "profile-results.json")
        if run["source_status"] != "REAL_CLEANED_CSV":
            raise ValueError("Real company profiles are required")
        current = (run["source_sha256"], run["corpus_sha256"])
        fingerprint = fingerprint or current
        if current != fingerprint:
            raise ValueError("Different company or news snapshots")
        vectors = np.load(root / model / f"{model}.npz")
        selected = {
            entry["profile_id"]: vectors["queries"][i]
            for i, entry in enumerate(run["inputs"])
            if entry["variant"] == variant
        }
        scores = np.stack([selected[p["id"]] for p in labels["profiles"]]) @ vectors["documents"].T
        for row, indices in enumerate(ranked(scores)):
            for rank, index in enumerate(indices[:20], 1):
                fused[row, index] += 1 / (60 + rank)
        components.append(
            {
                "run": str(root),
                "model": model,
                "variant": variant,
                "metadata": run["models"][model]["metadata"],
            }
        )

    if fingerprint[1] != hashlib.sha256(args.corpus.read_bytes()).hexdigest():
        raise ValueError("The corpus differs from the saved vectors")
    runs = [
        {
            "profile_id": profile["id"],
            "top5": [
                {**corpus[int(index)], "score": float(fused[row, index])} for index in indices[:5]
            ],
        }
        for row, (profile, indices) in enumerate(
            zip(labels["profiles"], ranked(fused), strict=True)
        )
    ]
    result = {
        "method": "equal-weight RRF",
        "k": 60,
        "depth": 20,
        "components": components,
        "corpus_sha256": fingerprint[1],
        "judgments_sha256": hashlib.sha256(args.judgments.read_bytes()).hexdigest(),
        "scope": "Exploratory fusion ablation after single-model results were observed.",
        "evaluation": evaluate(runs, labels, corpus),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result["evaluation"]["mean"]))


if __name__ == "__main__":
    main()
