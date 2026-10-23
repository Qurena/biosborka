"""Versioned RoSBERTa index over backend UUIDs, with full-text window aggregation."""

import hashlib
import json
import time
from pathlib import Path

from app.ml.backend import fingerprint
from experiments.context_policy import token_windows

REPOSITORY = "ai-forever/ru-en-RoSBERTa"
REVISION = "89fb1651989adbb1cfcfdedafd7d102951ad0555"


class Encoder:
    def __init__(self, model_directory, device="cpu"):
        if device not in {"cpu", "cuda"}:
            raise ValueError("Select cpu or cuda explicitly")
        self.directory = Path(model_directory)
        self.device = device
        self.model = self.tokenizer = self.torch = None
        expected = "afcb28012e36e06c978c3724728dd4b307be21df273eb42453ea69a65d29148e"
        self.configuration = {
            "repository": REPOSITORY,
            "revision": REVISION,
            "weights_sha256": expected,
            "tokenizer_files_sha256": {
                file.name: hashlib.sha256(file.read_bytes()).hexdigest()
                for file in sorted(self.directory.glob("*.json"))
            },
            "document_text_format": "title + newline + full text",
            "dimension": 1024,
            "pooling": "cls",
            "normalization": "L2",
            "dtype": "torch.float32" if device == "cpu" else "torch.float16",
            "document_prefix": "search_document: ",
            "profile_prefix": "search_query: ",
            "max_length": 512,
            "overflow": "all_windows_token_weighted_normalized_mean_then_L2",
        }
        self.fingerprint = fingerprint(self.configuration)

    def _load_model(self):
        if self.model is not None:
            return
        with (self.directory / "model.safetensors").open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != self.configuration["weights_sha256"]:
            raise ValueError("RoSBERTa weights differ from the pinned revision")
        import torch
        from transformers import AutoModel, AutoTokenizer

        torch.set_num_threads(8)
        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(self.directory, local_files_only=True)
        model = (
            AutoModel.from_pretrained(
                self.directory,
                local_files_only=True,
                dtype=torch.float32 if self.device == "cpu" else torch.float16,
                attn_implementation="sdpa",
                add_pooling_layer=False,
            )
            .to(self.device)
            .eval()
        )
        if model.config.hidden_size != 1024 or model.config.max_position_embeddings != 514:
            raise ValueError("Unexpected RoSBERTa configuration")
        self.model = model

    def encode(self, texts, query=False):
        import numpy as np

        if not texts:
            return np.empty((0, 1024), dtype=np.float32), []
        self._load_model()
        import torch.nn.functional as functional

        prefix = self.configuration["profile_prefix" if query else "document_prefix"]
        windows, owners, weights, counts = [], [], [], []
        for owner, value in enumerate(texts):
            chunks, lengths, _ = token_windows(self.tokenizer, value, prefix, 512, "chunk")
            windows.extend(chunks)
            owners.extend([owner] * len(chunks))
            weights.extend(lengths)
            counts.append(len(chunks))
        pooled = np.zeros((len(texts), 1024), dtype=np.float32)
        with self.torch.inference_mode():
            for start in range(0, len(windows), 8):
                batch = self.tokenizer.pad(
                    {"input_ids": windows[start : start + 8]}, padding=True, return_tensors="pt"
                ).to(self.device)
                vectors = functional.normalize(
                    self.model(**batch).last_hidden_state[:, 0].float(), dim=1
                )
                for offset, vector in enumerate(vectors.cpu().numpy()):
                    index = start + offset
                    pooled[owners[index]] += vector * weights[index]
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        if not np.isfinite(pooled).all() or (norms == 0).any():
            raise ValueError("Invalid embeddings")
        return pooled / norms, counts


def build_index(news, encoder, directory):
    import numpy as np

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    identity = {
        "encoder_fingerprint": encoder.fingerprint,
        "news": [
            {
                "id": row["id"],
                "text_hash": fingerprint({"title": row["title"], "text": row["text"]}),
            }
            for row in news
        ],
    }
    index_id = fingerprint(identity)
    path = directory / f"{index_id}.npz"
    metadata_path = directory / f"{index_id}.json"
    if path.exists() and metadata_path.exists():
        with np.load(path, allow_pickle=False) as stored:
            vectors = stored["vectors"]
            if stored["ids"].tolist() != [r["id"] for r in news]:
                raise ValueError("Index UUIDs differ from the corpus")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if metadata["identity"] != identity or not np.isfinite(vectors).all():
            raise ValueError("Index provenance mismatch")
        if vectors.shape != (len(news), 1024) or not np.allclose(
            np.linalg.norm(vectors, axis=1), 1, atol=1e-4
        ):
            raise ValueError("Invalid index shape or vector norms")
        if hasattr(encoder, "remember"):
            encoder.remember(
                [r["title"] + "\n" + r["text"] for r in news], vectors, metadata["document_chunks"]
            )
        return vectors, {**metadata, "cache_hit": True}
    started = time.perf_counter()
    vectors, chunks = encoder.encode([r["title"] + "\n" + r["text"] for r in news])
    np.savez_compressed(path, vectors=vectors, ids=np.array([r["id"] for r in news]))
    metadata = {
        "index_id": index_id,
        "identity": identity,
        "encoder": encoder.configuration,
        "document_count": len(news),
        "document_chunks": chunks,
        "encoding_seconds": time.perf_counter() - started,
        "storage": "portable NPZ; shared PostgreSQL vector migration not applied",
    }
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return vectors, {**metadata, "cache_hit": False}


def retrieve(profile, news, encoder, cache_directory, limit=5, candidate_count=None):
    import numpy as np

    if not 1 <= limit <= 5:
        raise ValueError("Top-5 is the current contract")
    if candidate_count is not None and candidate_count <= 0:
        raise ValueError("Candidate count must be positive or None for the whole corpus")
    selected_index = next(
        i
        for i, company in enumerate(profile["companies"])
        if company["synthetic_u"] == profile["selected_company_id"]
    )
    selected = profile["companies"][selected_index]
    industries = (
        [{"name": selected["industry"], "company_ids": [selected["synthetic_u"]]}]
        if selected["industry"]
        else []
    )
    result = {
        "status": "empty",
        "reason": "NO_NEWS_IN_WINDOW" if not news else "PROFILE_HAS_NO_INDUSTRY",
        "relevance_scope": "selected_company",
        "profile_hash": profile["profile_hash"],
        "encoder_fingerprint": encoder.fingerprint,
        "ranking_method": "cosine",
        "candidate_policy": {
            "requested": candidate_count,
            "available": len(news),
            "used": 0,
            "method": "all_available" if candidate_count is None else "top_cosine",
        },
        "items": [],
        "candidates": [],
    }
    if not news or not industries:
        return result
    documents, metadata = build_index(news, encoder, cache_directory)
    queries, query_chunks = encoder.encode(
        ["Вид деятельности компании: " + industry["name"] + "." for industry in industries],
        query=True,
    )
    scores = queries @ documents.T
    winners = scores.argmax(axis=0)
    best = scores.max(axis=0)
    candidates = sorted(
        {int(i) for row in scores for i in np.argsort(-row, kind="stable")[:candidate_count]},
        key=lambda i: (-float(best[i]), news[i]["id"]),
    )
    for rank, i in enumerate(candidates, 1):
        industry_index = int(winners[i])
        result["candidates"].append(
            {
                "news_id": news[i]["id"],
                "rank": rank,
                "cosine_score": max(-1.0, min(1.0, float(best[i]))),
                "reranker_score": None,
                "matched_company_ids": industries[industry_index]["company_ids"],
                "profile_evidence_paths": [f"/companies/{selected_index}/industry"],
            }
        )
    result.update(
        status="ready",
        reason=None,
        items=result["candidates"][:limit],
        index=metadata,
        query_chunks=query_chunks,
    )
    result["candidate_policy"]["used"] = len(candidates)
    return result
