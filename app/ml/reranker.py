"""Qwen scoring of backend news UUIDs against factual, explicitly scoped profiles."""

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

from app.ml.backend import fingerprint
from experiments.reranker_protocol import PREFIX, RERANKERS, SUFFIX, TASKS

CONTEXT_TOKENS = 32768  # Published supported context, rather than the model-card 8192 example.
RERANKER_KEYS = [*RERANKERS, "bge_m3", "mxbai_base"]
SCOPE = (
    "The selected legal entity and the matched group members are distinct. "
    "A third party's license, export permit or contract is not this group's permission. "
    "Group membership does not establish that the selected entity has another member's activity. "
    "These data describe industry relevance only; payment exposures are not inferred here."
)


def build_pairs(profile, retrieval, news, query_mode="facts", *, pair_formatter=None):
    if query_mode not in {"facts", "activity", "business"}:
        raise ValueError("Select facts, activity or business representation")
    if retrieval["profile_hash"] != profile["profile_hash"]:
        raise ValueError("Retrieval uses a different business profile")
    by_id = {row["id"]: row for row in news}
    if len(by_id) != len(news):
        raise ValueError("Duplicate news UUID")
    companies = {row["synthetic_u"]: row for row in profile["companies"]}
    selected = companies[profile["selected_company_id"]]
    candidates = retrieval["candidates"]
    if len({item["news_id"] for item in candidates}) != len(candidates):
        raise ValueError("Duplicate retrieval candidate")
    if candidates:
        indexed_news = retrieval.get("index", {}).get("identity", {}).get("news")
        current_news = [
            {
                "id": row["id"],
                "text_hash": fingerprint({"title": row["title"], "text": row["text"]}),
            }
            for row in news
        ]
        if indexed_news != current_news:
            raise ValueError("Reranking corpus differs from the encoded news snapshot")
    pairs = []
    for item in candidates:
        source = by_id[item["news_id"]]
        # Evidence selection follows the retrieved activity, not a character/token budget.
        # All selected-entity facts and the entire news text are retained.
        query = {
            "selected_company": selected,
            "limitations": profile["limitations"],
            "scope": (
                "Assess relevance to this selected legal entity's documented business only. "
                "Other members' industries are not this recipient's activities. "
                "The input is a business profile, not a question. " + SCOPE
            ),
        }
        if query_mode == "business":
            query_text = (
                "Деловые новости для компании. Вид деятельности: «"
                + selected["industry"]
                + "». Связь новости с работой предприятия и его отраслью."
            )
        elif query_mode == "activity":
            query_text = selected["industry"]
        else:
            query_text = json.dumps(query, ensure_ascii=False, sort_keys=True)
        instruction = TASKS["facts"] if query_mode == "facts" else TASKS["industry"]
        document = source["title"] + "\n" + source["text"]
        pairs.append(
            pair_formatter(query_text, document)
            if pair_formatter is not None
            else PREFIX
            + f"<Instruct>: {instruction}\n<Query>: "
            + query_text
            + "\n<Document>: "
            + document
            + SUFFIX
        )
    return pairs


class QwenScorer:
    """Plan without Torch; load verified local weights only when scoring is requested."""

    def __init__(
        self,
        models_directory,
        model_key="reranker4b",
        device="cpu",
        query_mode="facts",
    ):
        if device not in {"cpu", "cuda"}:
            raise ValueError("Select cpu or cuda explicitly")
        repository, revision, folder, _ = RERANKERS[model_key]
        self.directory = Path(models_directory) / folder
        self.tokenizer = None
        manifest_name = (
            "reranker4b-downloads.json"
            if model_key == "reranker4b"
            else "reranker-model-downloads.json"
        )
        manifest = Path(__file__).resolve().parents[2] / "experiments" / manifest_name
        self.files = [
            entry for entry in json.loads(manifest.read_text()) if entry["folder"] == folder
        ]
        if not self.files or any(entry["revision"] != revision for entry in self.files):
            raise ValueError("Reranker download manifest differs from the pinned revision")
        self.device = device
        if query_mode not in {"facts", "activity", "business"}:
            raise ValueError("Select facts, activity or business representation")
        self.query_mode = query_mode
        self.configuration = {
            "repository": repository,
            "revision": revision,
            "weights_sha256": {entry["filename"]: entry["sha256"] for entry in self.files},
            "local_configuration_sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.directory.glob("*.json"))
            },
            "dtype": "float32" if device == "cpu" else "bfloat16",
            "supported_context_tokens": CONTEXT_TOKENS,
            "instruction": TASKS["facts"] if query_mode == "facts" else TASKS["industry"],
            "query_mode": query_mode,
            "scope": SCOPE,
            "relevance_scope": "selected_company",
            "scoring": "softmax(no, yes); not calibrated relevance probability",
            "input_policy": "whole news; selected-entity query representation; no truncation",
        }
        self.fingerprint = fingerprint(self.configuration)

    def tokenize(self, pairs):
        if self.tokenizer is None:
            from tokenizers import Tokenizer

            self.tokenizer = Tokenizer.from_file(str(self.directory / "tokenizer.json"))
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
        tokens = [self.tokenizer.encode(pair, add_special_tokens=False).ids for pair in pairs]
        if any(not row or len(row) > CONTEXT_TOKENS for row in tokens):
            raise ValueError("Reranker pair exceeds supported context; input was not truncated")
        return tokens

    def plan(self, pairs):
        return {
            "configuration": self.configuration,
            "fingerprint": self.fingerprint,
            "input_hash": fingerprint(pairs),
            "pair_token_lengths": [len(row) for row in self.tokenize(pairs)],
            "pair_count": len(pairs),
            "weights_loaded": False,
        }

    def score(self, pairs):
        import torch
        import torch.nn.functional as functional
        from transformers import AutoModelForCausalLM

        tokens = self.tokenize(pairs)
        if not tokens:
            return [], {**self.plan(pairs), "weights_loaded": False}
        for entry in self.files:
            with (self.directory / entry["filename"]).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                    raise ValueError("Reranker weights differ from the pinned revision")
        torch.set_num_threads(8)
        model = (
            AutoModelForCausalLM.from_pretrained(
                self.directory,
                local_files_only=True,
                attn_implementation="sdpa",
                dtype=torch.float32 if self.device == "cpu" else torch.bfloat16,
            )
            .to(self.device)
            .eval()
        )
        ids = [self.tokenizer.token_to_id(word) for word in ("no", "yes")]
        if any(value is None for value in ids) or ids[0] == ids[1]:
            raise ValueError("Missing Qwen decision token")
        weights = model.get_output_embeddings().weight[ids]
        scores = []
        projection_error = None
        started = time.perf_counter()
        with torch.inference_mode():
            for row in tokens:
                # A single complete pair avoids length-dependent padding allocations.
                batch = {"input_ids": torch.tensor([row], device=self.device)}
                hidden = model.model(**batch, use_cache=False).last_hidden_state[:, -1]
                logits = functional.linear(hidden, weights).float()
                if projection_error is None:
                    reference = (
                        model(**batch, use_cache=False, logits_to_keep=1).logits[:, -1, ids].float()
                    )
                    projection_error = float((logits - reference).abs().max())
                    if not torch.allclose(logits, reference, atol=0.04, rtol=0.01):
                        raise ValueError("Two-logit projection differs from the model head")
                scores.append(float(logits.softmax(dim=-1)[0, 1]))
        return scores, {
            **self.plan(pairs),
            "weights_loaded": True,
            "weights_verified": True,
            "seconds": time.perf_counter() - started,
            "projection_reference_sample_max_error": projection_error,
        }


def make_scorer(models_directory, model_key, device="cpu", query_mode="activity"):
    if model_key in RERANKERS:
        return QwenScorer(models_directory, model_key, device, query_mode)
    from app.ml.alternative_rerankers import AlternativeScorer

    return AlternativeScorer(models_directory, model_key, device, query_mode)


def rerank(profile, retrieval, news, scorer):
    builder = getattr(scorer, "build_pairs", None)
    pairs = (
        builder(profile, retrieval, news)
        if builder is not None
        else build_pairs(profile, retrieval, news, getattr(scorer, "query_mode", "facts"))
    )
    if not pairs:
        return {**retrieval, "reranker": {"status": "not_needed", "pair_count": 0}}
    scores, metadata = scorer.score(pairs)
    if len(scores) != len(pairs) or any(not math.isfinite(s) or not 0 <= s <= 1 for s in scores):
        raise ValueError("Invalid reranker scores")
    candidates = [
        {**item, "retrieval_rank": item["rank"], "reranker_score": score}
        for item, score in zip(retrieval["candidates"], scores, strict=True)
    ]
    selected_index = next(
        i
        for i, company in enumerate(profile["companies"])
        if company["synthetic_u"] == profile["selected_company_id"]
    )
    candidates = [
        {
            **item,
            "cosine_matched_company_ids": item["matched_company_ids"],
            "cosine_profile_evidence_paths": item["profile_evidence_paths"],
            "matched_company_ids": [profile["selected_company_id"]],
            "profile_evidence_paths": [f"/companies/{selected_index}/industry"],
        }
        for item in candidates
    ]
    candidates.sort(
        key=lambda item: (-item["reranker_score"], -item["cosine_score"], item["news_id"])
    )
    candidates = [{**item, "rank": rank} for rank, item in enumerate(candidates, 1)]
    return {
        **retrieval,
        "ranking_method": getattr(scorer, "ranking_method", "cosine_then_qwen_reranker"),
        "candidates": candidates,
        "items": candidates[:5],
        "reranker": {**metadata, "fingerprint": scorer.fingerprint},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--models-dir", type=Path, default=Path("data/models"))
    parser.add_argument("--model", choices=RERANKER_KEYS, default="reranker4b")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument(
        "--query-mode", choices=["facts", "activity", "business"], default="activity"
    )
    parser.add_argument(
        "--score-cache-dir", type=Path, default=Path("data/ml-index/reranker-scores")
    )
    parser.add_argument("--cache-only", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Output exists; select a fresh file")
    source = json.loads(args.input.read_text(encoding="utf-8"))
    scorer = make_scorer(args.models_dir, args.model, args.device, args.query_mode)
    if args.plan_only:
        builder = getattr(scorer, "build_pairs", None)
        pairs = (
            builder(source["profile"], source["retrieval"], source["news"])
            if builder is not None
            else build_pairs(
                source["profile"], source["retrieval"], source["news"], args.query_mode
            )
        )
        output = scorer.plan(pairs)
    else:
        from app.ml.score_cache import CachedScorer

        scorer = CachedScorer(scorer, args.score_cache_dir, allow_inference=not args.cache_only)
        output = {key: value for key, value in source.items() if key != "digest"}
        output["retrieval"] = rerank(source["profile"], source["retrieval"], source["news"], scorer)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "plan_only": args.plan_only}))


if __name__ == "__main__":
    main()
