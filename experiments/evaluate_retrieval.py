"""Compare profile-driven retrieval against frozen, explicitly provisional judgments."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from experiments.retrieval import metrics, read_json


def evaluate(runs, judgments, corpus):
    import numpy as np

    by_id = {row["profile_id"]: row for row in runs}
    if set(by_id) != {p["id"] for p in judgments["profiles"]}:
        raise ValueError("Profile population differs from the frozen judgments")
    indices = {row["url"]: i for i, row in enumerate(corpus)}
    order = np.array(
        [[indices[n["url"]] for n in by_id[p["id"]]["top5"]] for p in judgments["profiles"]]
    )
    result = metrics(order, judgments["profiles"], corpus)
    frequencies = Counter(n["url"] for run in runs for n in run["top5"])
    result["common_top5_documents"] = frequencies.most_common(5)
    for row, profile in zip(result["queries"], judgments["profiles"], strict=True):
        row["profile_id"] = row.pop("query_id")
        row["top1_grade"] = profile["relevant"].get(row["top5"][0].rsplit("/", 1)[-1], 0)
    result["mean"]["top1_relevant_rate"] = float(
        np.mean([row["top1_grade"] > 0 for row in result["queries"]])
    )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", type=Path, required=True)
    parser.add_argument(
        "--judgments", type=Path, default=Path("experiments/retrieval_judgments.json")
    )
    parser.add_argument("--corpus", type=Path, default=Path("data/rag-experiments/corpus.json"))
    parser.add_argument(
        "--output", type=Path, default=Path("data/rag-experiments/embedding-models/comparison.json")
    )
    args = parser.parse_args()
    corpus = read_json(args.corpus)
    labels = read_json(args.judgments)
    known = {n["url"].rsplit("/", 1)[-1] for n in corpus}
    assert all(set(p["relevant"]) <= known for p in labels["profiles"])
    corpus_hash = hashlib.sha256(args.corpus.read_bytes()).hexdigest()
    combined, metadata, input_texts = {}, {}, {}
    source_hash = None
    for root in args.runs:
        artifact = read_json(root / "profile-results.json")
        if (
            artifact["corpus_sha256"] != corpus_hash
            or artifact["source_status"] != "REAL_CLEANED_CSV"
        ):
            raise ValueError("Different corpus or artificial profile source")
        source_hash = source_hash or artifact["source_sha256"]
        if artifact["source_sha256"] != source_hash:
            raise ValueError("Company source changed between model runs")
        for entry in artifact["inputs"]:
            key = (entry["profile_id"], entry["variant"])
            if key in input_texts and input_texts[key] != entry["text"]:
                raise ValueError(f"Different profile text for {key}")
            input_texts[key] = entry["text"]
        for name, model in artifact["models"].items():
            metadata[name] = model["metadata"]
            for variant in {r["variant"] for r in model["runs"]}:
                key = name + "/" + variant
                runs = [r for r in model["runs"] if r["variant"] == variant]
                measured = evaluate(runs, labels, corpus)
                if key in combined and combined[key]["queries"] != measured["queries"]:
                    raise ValueError("Conflicting duplicate model run")
                combined[key] = measured
    result = {
        "scope": labels["scope"],
        "rubric": labels["rubric"],
        "corpus_sha256": corpus_hash,
        "company_source_sha256": source_hash,
        "judgments_sha256": hashlib.sha256(args.judgments.read_bytes()).hexdigest(),
        "model_metadata": metadata,
        "results": combined,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for key, value in sorted(combined.items(), key=lambda item: -item[1]["mean"]["ndcg@5"]):
        print(key, json.dumps(value["mean"]), flush=True)


if __name__ == "__main__":
    main()
