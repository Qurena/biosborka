"""Pinned multilingual alternatives using their native classification protocols."""

import hashlib
import json
import time
from pathlib import Path

from app.ml.backend import fingerprint
from app.ml.reranker import build_pairs

ALTERNATIVES = {
    "bge_m3": ("BAAI/bge-reranker-v2-m3", "bge-reranker-v2-m3", 8192),
    "mxbai_base": ("mixedbread-ai/mxbai-rerank-base-v2", "mxbai-rerank-base-v2", 32768),
}


class AlternativeScorer:
    def __init__(self, models_directory, model_key, device="cpu", query_mode="activity"):
        if device not in {"cpu", "cuda"}:
            raise ValueError("Select cpu or cuda explicitly")
        repository, folder, self.context_tokens = ALTERNATIVES[model_key]
        self.directory = Path(models_directory) / folder
        self.model_key, self.device, self.query_mode = model_key, device, query_mode
        self.tokenizer = None
        manifest = Path(__file__).resolve().parents[2] / "experiments"
        entries = json.loads((manifest / "alternative-reranker-downloads.json").read_text())
        self.files = [row for row in entries if row["folder"] == folder]
        if not self.files or any(row["repository"] != repository for row in self.files):
            raise ValueError("Missing pinned alternative reranker manifest")
        self.ranking_method = "cosine_then_" + model_key
        self.configuration = {
            "repository": repository,
            "revision": self.files[0]["revision"],
            "weights_sha256": {row["filename"]: row["sha256"] for row in self.files},
            "local_configuration_sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.directory.glob("*"))
                if p.suffix in {".json", ".jinja"}
            },
            "dtype": "float32" if device == "cpu" else "bfloat16",
            "supported_context_tokens": self.context_tokens,
            "query_mode": query_mode,
            "relevance_scope": "selected_company",
            "protocol": "native sequence classifier"
            if model_key == "bge_m3"
            else "native 0/1 chat template",
            "input_policy": "whole news; no truncation",
            "scoring": "sigmoid logit; not calibrated relevance probability",
        }
        self.fingerprint = fingerprint(self.configuration)

    def build_pairs(self, profile, retrieval, news):
        return build_pairs(
            profile,
            retrieval,
            news,
            self.query_mode,
            pair_formatter=lambda query, document: json.dumps(
                [query, document], ensure_ascii=False
            ),
        )

    def tokenize(self, pairs):
        if self.tokenizer is None:
            from transformers import AutoTokenizer

            self.tokenizer = AutoTokenizer.from_pretrained(self.directory, local_files_only=True)
            self.tokenizer.model_max_length = self.context_tokens
        tokens = []
        for pair in pairs:
            query, document = json.loads(pair)
            if self.model_key == "bge_m3":
                row = self.tokenizer(query, document, truncation=False)["input_ids"]
            else:
                row = self.tokenizer.apply_chat_template(
                    [
                        {"role": "query", "content": query},
                        {"role": "document", "content": document},
                    ],
                    tokenize=True,
                    add_generation_prompt=False,
                    return_dict=False,
                )
            if not row or len(row) > self.context_tokens:
                raise ValueError("Reranker pair exceeds supported context; input was not truncated")
            tokens.append(row)
        return tokens

    def plan(self, pairs):
        return {
            "configuration": self.configuration,
            "fingerprint": self.fingerprint,
            "pair_count": len(pairs),
            "pair_token_lengths": [len(row) for row in self.tokenize(pairs)],
            "weights_loaded": False,
        }

    def score(self, pairs):
        import torch
        from transformers import AutoModelForCausalLM, AutoModelForSequenceClassification

        tokens = self.tokenize(pairs)
        for row in self.files:
            with (self.directory / row["filename"]).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != row["sha256"]:
                    raise ValueError("Reranker weights differ from pinned revision")
        torch.set_num_threads(8)
        loader = (
            AutoModelForSequenceClassification
            if self.model_key == "bge_m3"
            else AutoModelForCausalLM
        )
        model = (
            loader.from_pretrained(
                self.directory,
                local_files_only=True,
                attn_implementation="sdpa",
                dtype=torch.float32 if self.device == "cpu" else torch.bfloat16,
            )
            .to(self.device)
            .eval()
        )
        scores = []
        projection_error = None
        started = time.perf_counter()
        with torch.inference_mode():
            for row in tokens:
                batch = {"input_ids": torch.tensor([row], device=self.device)}
                if self.model_key == "bge_m3":
                    score = model(**batch).logits.float().reshape(-1).sigmoid()[0]
                else:
                    # These verbalizer IDs are published in 1_LogitScore/config.json.
                    hidden = model.model(**batch, use_cache=False).last_hidden_state[:, -1]
                    weights = model.get_output_embeddings().weight[[15, 16]]
                    logits = torch.nn.functional.linear(hidden, weights).float()
                    if projection_error is None:
                        reference = (
                            model(**batch, use_cache=False, logits_to_keep=1)
                            .logits[:, -1, [15, 16]]
                            .float()
                        )
                        projection_error = float((logits - reference).abs().max())
                        if not torch.allclose(logits, reference, atol=0.04, rtol=0.01):
                            raise ValueError("Two-logit projection differs from the model head")
                    score = logits.softmax(-1)[0, 1]
                scores.append(float(score))
        return scores, {
            "configuration": self.configuration,
            "weights_loaded": True,
            "weights_verified": True,
            "pair_count": len(pairs),
            "pair_token_lengths": [len(row) for row in tokens],
            "seconds": time.perf_counter() - started,
            "projection_reference_sample_max_error": projection_error,
        }
