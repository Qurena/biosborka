"""Qwen yes/no reranking of actual profiles and full news; no generated user questions."""

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np

from experiments.evaluate_retrieval import evaluate
from experiments.generate_digest import compact_profile
from experiments.retrieval import ranked, read_json

RERANKERS = {
    "reranker06": (
        "Qwen/Qwen3-Reranker-0.6B",
        "e61197ed45024b0ed8a2d74b80b4d909f1255473",
        "qwen3-reranker-06b",
        4,
    ),
    "reranker4b": (
        "Qwen/Qwen3-Reranker-4B",
        "22e683669bc0f0bd69640a1354a6d0aebcfeede5",
        "qwen3-reranker-4b",
        2,
    ),
}
PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query "
    'and the Instruct provided. Note that the answer can only be "yes" or "no".'
    "<|im_end|>\n<|im_start|>user\n"
)
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
TASKS = {
    "industry": (
        "Given a factual company activity description, retrieve business news relevant to "
        "that activity. The Query is a company profile, not a question from a user."
    ),
    "facts": (
        "Given a factual company profile, identify news with a specific, supported channel "
        "of relevance to its documented activity or exposures. Conditional relevance is "
        "acceptable only when grounded in a documented profile fact. Do not assume trade "
        "direction, settlement currencies, a specific product assortment, foreign operations, "
        "group ownership, or supplier/customer roles of payment counterparties. Mere shared "
        "broad sector vocabulary is insufficient. The Query is a profile, not a user question."
    ),
}


def score_all(profiles, corpus, modes, output, model_key):
    import torch
    import torch.nn.functional as functional
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.set_num_threads(8)
    torch.manual_seed(0)
    repository, revision, local_folder, batch_size = RERANKERS[model_key]
    folder = Path("data/models") / local_folder
    tokenizer = AutoTokenizer.from_pretrained(folder, local_files_only=True, padding_side="left")
    model = (
        AutoModelForCausalLM.from_pretrained(
            folder, local_files_only=True, dtype=torch.bfloat16, attn_implementation="sdpa"
        )
        .to("cuda")
        .eval()
    )
    torch.cuda.reset_peak_memory_stats()
    yesno_ids = [tokenizer.convert_tokens_to_ids(t) for t in ["no", "yes"]]
    output_weights = model.get_output_embeddings().weight[yesno_ids]
    matrices, metadata = {}, {}
    projection_error = None
    for mode in modes:
        pairs, lengths = [], []
        for p in profiles:
            query = (
                p["profile"]["industry"]
                if mode == "industry"
                else json.dumps(compact_profile(p["profile"]), ensure_ascii=False, sort_keys=True)
            )
            for news in corpus:
                text = (
                    PREFIX
                    + f"<Instruct>: {TASKS[mode]}\n<Query>: {query}\n<Document>: "
                    + news["title"]
                    + "\n"
                    + news["text"]
                    + SUFFIX
                )
                tokens = tokenizer.encode(text, add_special_tokens=False)
                if len(tokens) > 32768:
                    raise ValueError(
                        "Pair exceeds the supported model context; no silent truncation"
                    )
                pairs.append(tokens)
                lengths.append(len(tokens))
        scores = []
        if projection_error is None:
            sample = tokenizer.pad({"input_ids": pairs[:1]}, padding=True, return_tensors="pt").to(
                "cuda"
            )
            with torch.inference_mode():
                expected = (
                    model(**sample, use_cache=False, logits_to_keep=1)
                    .logits[:, -1, yesno_ids]
                    .float()
                )
                hidden = model.model(**sample, use_cache=False).last_hidden_state[:, -1]
                actual = functional.linear(hidden, output_weights).float()
            projection_error = float((actual - expected).abs().max())
            if not torch.allclose(actual, expected, atol=0.04, rtol=0.01):
                raise ValueError("Optimized two-logit projection differs from the reference head")
        started = time.perf_counter()
        with torch.inference_mode():
            for offset in range(0, len(pairs), batch_size):
                batch = tokenizer.pad(
                    {"input_ids": pairs[offset : offset + batch_size]},
                    padding=True,
                    return_tensors="pt",
                ).to("cuda")
                hidden = model.model(**batch, use_cache=False).last_hidden_state[:, -1]
                # Exactly the two logits used by the model card; no generated text,
                # and no unnecessary [batch, sequence, vocabulary] allocation.
                logits = functional.linear(hidden, output_weights).float()
                scores.extend(logits.softmax(dim=-1)[:, 1].cpu().tolist())
        matrices[mode] = np.array(scores).reshape(len(profiles), len(corpus))
        metadata[mode] = {
            "repository": repository,
            "revision": revision,
            "batch_size": batch_size,
            "dtype": str(model.dtype),
            "projection_reference_sample_max_error": projection_error,
            "task": TASKS[mode],
            "context_limit": 32768,
            "truncated_pairs": 0,
            "pair_token_lengths": lengths,
            "pair_count": len(pairs),
            "seconds": time.perf_counter() - started,
            "cuda_peak_allocated_mb": torch.cuda.max_memory_allocated() / 1024**2,
            "scoring": "softmax(no, yes) on the final input token; not calibrated probability",
        }
        print(mode, "scored", len(pairs), "pairs; max tokens", max(lengths), flush=True)
    np.savez(output / "reranker-scores.npz", **matrices)
    (output / "reranker-metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return matrices, metadata


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", type=Path, required=True)
    parser.add_argument("--model", choices=list(RERANKERS), default="reranker06")
    parser.add_argument("--profiles", type=Path)
    parser.add_argument("--modes", nargs="+", choices=list(TASKS), default=list(TASKS))
    parser.add_argument("--variants", nargs="+", default=["industry", "core", "facts"])
    parser.add_argument("--candidate-count", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reuse-scores", type=Path)
    parser.add_argument("--corpus", type=Path, default=Path("data/rag-experiments/corpus.json"))
    parser.add_argument(
        "--judgments", type=Path, default=Path("experiments/retrieval_judgments.json")
    )
    args = parser.parse_args()
    if not 5 <= args.candidate_count:
        parser.error("At least five retrieval candidates are required")
    args.output.mkdir(parents=True, exist_ok=True)
    source = read_json(args.runs[0] / "profile-results.json")
    corpus = read_json(args.corpus)
    if hashlib.sha256(args.corpus.read_bytes()).hexdigest() != source["corpus_sha256"]:
        raise ValueError("News snapshot changed")
    profile_source = read_json(args.profiles) if args.profiles else source
    if profile_source["source_sha256"] != source["source_sha256"]:
        raise ValueError("Company snapshot differs for the profile context")
    profiles = profile_source["profiles"]
    if [p["id"] for p in profiles] != [p["id"] for p in source["profiles"]]:
        raise ValueError("Profile order differs")
    provenance = {
        "profiles_sha256": hashlib.sha256(
            json.dumps(profiles, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest(),
        "corpus_sha256": source["corpus_sha256"],
        "tasks": TASKS,
        "repository": RERANKERS[args.model][0],
        "revision": RERANKERS[args.model][1],
    }
    if args.reuse_scores:
        old = read_json(args.reuse_scores / "score-provenance.json")
        if old != provenance:
            raise ValueError("Cached scores use different profiles, news, instructions or model")
        matrices = dict(np.load(args.reuse_scores / "reranker-scores.npz"))
        metadata = read_json(args.reuse_scores / "reranker-metadata.json")
    else:
        matrices, metadata = score_all(profiles, corpus, args.modes, args.output, args.model)
        (args.output / "score-provenance.json").write_text(
            json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    result = {**source, "profiles": profiles, "models": {}}
    labels, evaluation = read_json(args.judgments), {}

    def append(model_key, variant, scores, candidate_orders=None):
        runs = []
        for i, p in enumerate(profiles):
            allowed = (
                candidate_orders[i] if candidate_orders is not None else np.arange(len(corpus))
            )
            order = allowed[np.argsort(-scores[i, allowed], kind="stable")][:5]
            runs.append(
                {
                    "profile_id": p["id"],
                    "variant": variant,
                    "top5": [{**corpus[int(j)], "score": float(scores[i, j])} for j in order],
                }
            )
        result["models"].setdefault(model_key, {"metadata": {"method": "reranking"}, "runs": []})
        result["models"][model_key]["runs"].extend(runs)
        evaluation[model_key + "/" + variant] = evaluate(runs, labels, corpus)

    for mode in args.modes:
        append(args.model + "-" + mode + "-all80", mode, matrices[mode])
    for folder in args.runs:
        artifact = read_json(folder / "profile-results.json")
        if (artifact["source_sha256"], artifact["corpus_sha256"]) != (
            source["source_sha256"],
            source["corpus_sha256"],
        ):
            raise ValueError("Source snapshot differs")
        for name, model in artifact["models"].items():
            if "dimension" not in model["metadata"]:
                continue
            vectors = np.load(folder / name / f"{name}.npz")
            for variant in args.variants:
                positions = {
                    r["profile_id"]: i
                    for i, r in enumerate(artifact["inputs"])
                    if r["variant"] == variant
                }
                if not positions:
                    continue
                queries = np.stack([vectors["queries"][positions[p["id"]]] for p in profiles])
                candidates = ranked(queries @ vectors["documents"].T)[:, : args.candidate_count]
                for mode in args.modes:
                    key = args.model + "-" + mode + "+" + name
                    append(key, variant, matrices[mode], candidates)
                    summary = result["models"][key]["metadata"]
                    summary.setdefault("retrieval_sources", {})[variant] = {
                        "run": str(folder),
                        "metadata": model["metadata"],
                    }
                    summary.update(
                        {
                            "reranker": metadata[mode],
                            "retriever": model["metadata"],
                            "candidate_count": args.candidate_count,
                        }
                    )
    (args.output / "profile-results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (args.output / "evaluation.json").write_text(
        json.dumps(evaluation, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for key, value in sorted(evaluation.items(), key=lambda item: -item[1]["mean"]["ndcg@5"]):
        print(key, json.dumps(value["mean"]), flush=True)


if __name__ == "__main__":
    main()
