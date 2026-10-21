"""Ranking diagnostics: random expectation, paired bootstrap, candidate ceilings, review grid."""

import argparse
import copy
import csv
import json
import math
from pathlib import Path

import numpy as np

from experiments.evaluate_retrieval import evaluate
from experiments.retrieval import metrics, ranked, read_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference", default="qwen3-06b/core")
    parser.add_argument("--profiles", type=Path)
    parser.add_argument("--corpus", type=Path, default=Path("data/rag-experiments/corpus.json"))
    parser.add_argument(
        "--judgments", type=Path, default=Path("experiments/retrieval_judgments.json")
    )
    args = parser.parse_args()
    corpus, labels = read_json(args.corpus), read_json(args.judgments)
    direct = copy.deepcopy(labels)
    for profile in direct["profiles"]:
        profile["relevant"] = {k: g for k, g in profile["relevant"].items() if g == 2}
    direct["profiles"] = [p for p in direct["profiles"] if p["relevant"]]
    direct_ids = {p["id"] for p in direct["profiles"]}
    results, ceilings = {}, {}
    for root in args.runs:
        artifact = read_json(root / "profile-results.json")
        for name, model in artifact["models"].items():
            for variant in sorted({r["variant"] for r in model["runs"]}):
                key = name + "/" + variant
                runs = [r for r in model["runs"] if r["variant"] == variant]
                if key in results:
                    continue
                scored = evaluate(runs, labels, corpus)
                scored["direct_only_two_profiles"] = evaluate(
                    [r for r in runs if r["profile_id"] in direct_ids], direct, corpus
                )["mean"]
                results[key] = scored
                if "dimension" not in model["metadata"]:
                    continue
                data = np.load(root / name / f"{name}.npz")
                indices = {
                    r["profile_id"]: i
                    for i, r in enumerate(artifact["inputs"])
                    if r["variant"] == variant
                }
                queries = np.stack([data["queries"][indices[p["id"]]] for p in labels["profiles"]])
                orders = ranked(queries @ data["documents"].T)[:, :20]
                ideal_reachable, recalls = [], []
                for order, profile in zip(orders, labels["profiles"], strict=True):
                    grades = np.array(
                        [profile["relevant"].get(n["url"].rsplit("/", 1)[-1], 0) for n in corpus]
                    )
                    ideal_reachable.append(order[np.argsort(-grades[order], kind="stable")])
                    recalls.append(float(np.sum(grades[order] > 0)) / len(profile["relevant"]))
                ceilings[key] = {
                    "recall@20": float(np.mean(recalls)),
                    "best_possible_ndcg@5_with_top20": metrics(
                        np.array(ideal_reachable), labels["profiles"], corpus
                    )["mean"]["ndcg@5"],
                }
    reference = np.array([r["ndcg@5"] for r in results[args.reference]["queries"]])
    rng = np.random.default_rng(20261022)
    bootstrap = rng.integers(0, len(reference), (10000, len(reference)))
    for result in results.values():
        values = np.array([r["ndcg@5"] for r in result["queries"]])
        result["bootstrap95_mean_ndcg"] = np.quantile(
            values[bootstrap].mean(1), [0.025, 0.975]
        ).tolist()
        result["paired_bootstrap95_delta_to_reference"] = np.quantile(
            (values - reference)[bootstrap].mean(1), [0.025, 0.975]
        ).tolist()
    random_expectation = []
    for p in labels["profiles"]:
        gains = [2**g - 1 for g in p["relevant"].values()]
        idcg = sum(g / math.log2(i + 2) for i, g in enumerate(sorted(gains, reverse=True)[:5]))
        random_expectation.append(
            (sum(gains) / len(corpus)) * sum(1 / math.log2(i + 2) for i in range(5)) / idcg
        )
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "diagnostics.json").write_text(
        json.dumps(
            {
                "reference": args.reference,
                "warning": "Exploratory bootstrap with six profiles; not independent validation.",
                "random_expected_ndcg@5": float(np.mean(random_expectation)),
                "results": results,
                "candidate_ceilings": ceilings,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    profile_source = (
        read_json(args.profiles)
        if args.profiles
        else read_json(args.runs[0] / "profile-results.json")
    )
    profiles = {p["id"]: p["profile"] for p in profile_source["profiles"]}
    with (args.output / "relevance-review.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            [
                "company_id",
                "activity",
                "known_products",
                "customs_countries",
                "profile_context_json",
                "news_url",
                "news_title",
                "news_text",
                "old_author_grade",
                "independent_review_grade",
                "reason",
            ]
        )
        for p in labels["profiles"]:
            profile = profiles[p["id"]]
            for n in corpus:
                writer.writerow(
                    [
                        p["id"],
                        profile["industry"],
                        ", ".join(profile["known_products"]),
                        ", ".join(profile["customs_countries"]),
                        json.dumps(profile, ensure_ascii=False, sort_keys=True),
                        n["url"],
                        n["title"],
                        n["text"],
                        p["relevant"].get(n["url"].rsplit("/", 1)[-1], 0),
                        "",
                        "",
                    ]
                )
    print("random expected nDCG@5", round(float(np.mean(random_expectation)), 4))
    print("review grid saved: 480 pairs; independent grades intentionally blank")


if __name__ == "__main__":
    main()
