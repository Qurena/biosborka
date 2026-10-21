"""Embedding and ranking helpers for the profile experiment."""

import json
import math
import time
from pathlib import Path

import numpy as np

from experiments.context_policy import token_windows

MODELS = {
    "e5-small": ("intfloat/multilingual-e5-small", "614241f622f53c4eeff9890bdc4f31cfecc418b3"),
    "bge-m3": ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181"),
    "rosberta-search": ("ai-forever/ru-en-RoSBERTa", "89fb1651989adbb1cfcfdedafd7d102951ad0555"),
    "rosberta-topic": ("ai-forever/ru-en-RoSBERTa", "89fb1651989adbb1cfcfdedafd7d102951ad0555"),
    "qwen3-06b": ("Qwen/Qwen3-Embedding-0.6B", "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"),
    "qwen3-4b": ("Qwen/Qwen3-Embedding-4B", "5cf2132abc99cad020ac570b19d031efec650f2b"),
    "e5-large-instruct": (
        "intfloat/multilingual-e5-large-instruct",
        "274baa43b0e13e37fafa6428dbc7938e62e5c439",
    ),
    "qwen3-8b-q8": ("Qwen/Qwen3-Embedding-8B-GGUF", "69d0e58a13e463cd99a9b83e3f5fee7c10265fab"),
}
# Limits documented by the model authors; not a common benchmark shortcut.
CONTEXT_LIMITS = {
    "e5-small": 512,
    "e5-large-instruct": 512,
    "rosberta-search": 512,
    "rosberta-topic": 512,
    "bge-m3": 8192,
    "qwen3-06b": 32768,
    "qwen3-4b": 32768,
    "qwen3-8b-q8": 32768,
}
QWEN_TASK = (
    "Given a factual company profile, retrieve business news relevant to its activity "
    "and documented exposures."
)


def pool_hidden(hidden, mask, mode):
    """Pooling follows each model card; last-token works with either padding side."""
    import torch

    if mode == "mean":
        return hidden.masked_fill(~mask[..., None].bool(), 0).sum(1) / mask.sum(1)[..., None]
    if mode == "cls":
        return hidden[:, 0]
    if mode == "last":
        positions = torch.arange(mask.shape[1], device=mask.device).expand_as(mask)
        indices = positions.masked_fill(~mask.bool(), -1).max(dim=1).values
        return hidden[torch.arange(hidden.shape[0], device=hidden.device), indices]
    raise ValueError("Unknown pooling mode")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def ranked(scores):
    return np.argsort(-scores, axis=1, kind="stable")


def metrics(order, queries, corpus):
    result = []
    for indices, query in zip(order, queries, strict=True):
        grades = query["relevant"]
        gains = [grades.get(corpus[i]["url"].rsplit("/", 1)[-1], 0) for i in indices[:5]]
        dcg = sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(gains))
        ideal = sorted(grades.values(), reverse=True)[:5]
        idcg = sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(ideal))
        hits = sum(g > 0 for g in gains)
        positive_count = sum(g > 0 for g in grades.values())
        result.append(
            {
                "query_id": query["id"],
                "recall@5": hits / positive_count if positive_count else None,
                "precision@5": hits / 5,
                "ndcg@5": dcg / idcg if idcg else None,
                "mrr@5": next((1 / (i + 1) for i, g in enumerate(gains) if g), 0)
                if positive_count
                else None,
                "top5": [corpus[int(i)]["url"] for i in indices[:5]],
            }
        )
    keys = ("recall@5", "precision@5", "ndcg@5", "mrr@5")
    averages = {}
    for key in keys:
        values = [r[key] for r in result if r[key] is not None]
        averages[key] = float(np.mean(values)) if values else None
    return {
        "mean": averages,
        "queries": result,
        "profiles_without_positive_judgments": [
            r["query_id"] for r in result if r["ndcg@5"] is None
        ],
    }


def dense(
    model_name, documents, query_texts, model_root, output, max_length=None, overflow="chunk"
):
    if model_name == "qwen3-8b-q8":
        from experiments.gguf_embeddings import dense_gguf

        return dense_gguf(documents, query_texts, model_root, output, max_length, overflow)
    import torch
    import torch.nn.functional as functional
    from transformers import AutoModel, AutoTokenizer

    torch.set_num_threads(8)
    torch.manual_seed(0)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    qwen = model_name.startswith("qwen3-")
    native_limit = CONTEXT_LIMITS[model_name]
    max_length = native_limit if max_length is None else max_length
    if not 1 <= max_length <= native_limit:
        raise ValueError("Unsupported context length for the selected model")
    folder = {
        "rosberta-search": "rosberta",
        "rosberta-topic": "rosberta",
        "qwen3-06b": "qwen3-embedding-06b",
        "qwen3-4b": "qwen3-embedding-4b",
    }.get(model_name, model_name)
    path = model_root / folder
    batch_size = 2 if model_name == "qwen3-4b" else 8
    pooling = "last" if qwen else ("mean" if model_name.startswith("e5-") else "cls")
    doc_prefix, profile_prefix = "", ""
    if model_name == "e5-small":
        doc_prefix, profile_prefix = "passage: ", "query: "
    elif model_name == "e5-large-instruct":
        profile_prefix = f"Instruct: {QWEN_TASK}\nQuery: "
    elif model_name == "rosberta-search":
        doc_prefix, profile_prefix = "search_document: ", "search_query: "
    elif model_name == "rosberta-topic":
        doc_prefix = profile_prefix = "clustering: "
    elif qwen:
        profile_prefix = f"Instruct: {QWEN_TASK}\nQuery:"
    dtype = torch.float32
    if device == "cuda":
        dtype = torch.bfloat16 if qwen and torch.cuda.is_bf16_supported() else torch.float16
    started = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(
        path, local_files_only=True, padding_side="left" if qwen else "right"
    )
    model = (
        AutoModel.from_pretrained(
            path, local_files_only=True, dtype=dtype, attn_implementation="sdpa"
        )
        .to(device)
        .eval()
    )
    load_seconds = time.perf_counter() - started
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()

    def encode(texts, prefix):
        windows, owners, weights, lengths, counts = [], [], [], [], []
        for owner, text in enumerate(texts):
            pieces, piece_weights, length = token_windows(
                tokenizer, text, prefix, max_length, overflow
            )
            windows.extend(pieces)
            owners.extend([owner] * len(pieces))
            weights.extend(piece_weights)
            lengths.append(length)
            counts.append(len(pieces))
        vectors = []
        started = time.perf_counter()
        with torch.inference_mode():
            for offset in range(0, len(windows), batch_size):
                tokens = tokenizer.pad(
                    {"input_ids": windows[offset : offset + batch_size]},
                    padding=True,
                    return_tensors="pt",
                ).to(device)
                hidden = model(**tokens, **({"use_cache": False} if qwen else {})).last_hidden_state
                pooled = pool_hidden(hidden, tokens["attention_mask"], pooling)
                vectors.append(functional.normalize(pooled.float(), p=2, dim=1).cpu().numpy())
        pieces = np.concatenate(vectors)
        pooled = np.zeros((len(texts), pieces.shape[1]), dtype=np.float32)
        for vector, owner, weight in zip(pieces, owners, weights, strict=True):
            pooled[owner] += vector * weight
        pooled /= np.linalg.norm(pooled, axis=1, keepdims=True)
        return pooled, time.perf_counter() - started, lengths, counts

    # A small warm-up is outside the measured encoding pass for every architecture.
    encode(documents[:1], doc_prefix)
    docs, doc_seconds, document_lengths, document_chunks = encode(documents, doc_prefix)
    queries, query_seconds, profile_lengths, profile_chunks = encode(query_texts, profile_prefix)
    if not np.isfinite(docs).all() or not np.isfinite(queries).all():
        raise ValueError("Non-finite embeddings")
    if not all(
        np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=0.001) for vectors in (docs, queries)
    ):
        raise ValueError("Invalid embedding norms")
    np.savez(output / f"{model_name}.npz", documents=docs, queries=queries)
    (output / f"{model_name}-vectors.json").write_text(
        json.dumps({"documents": docs.tolist(), "queries": queries.tolist()}), encoding="utf-8"
    )
    info = {
        "repository": MODELS[model_name][0],
        "revision": MODELS[model_name][1],
        "dimension": docs.shape[1],
        "device": device,
        "dtype": str(model.dtype),
        "load_seconds": load_seconds,
        "document_encoding_seconds": doc_seconds,
        "query_batch_seconds": query_seconds,
        "max_length": max_length,
        "model_context_limit": native_limit,
        "overflow_policy": overflow,
        "chunk_pooling": "token-weighted mean of normalized chunks, then L2",
        "document_chunks": document_chunks,
        "profile_chunks": profile_chunks,
        "batch_size": batch_size,
        "pooling": pooling,
        "document_prefix": doc_prefix,
        "profile_prefix": profile_prefix,
        "document_token_lengths": document_lengths,
        "profile_token_lengths": profile_lengths,
        "torch": torch.__version__,
        "cuda_peak_allocated_mb": torch.cuda.max_memory_allocated() / 1024**2
        if device == "cuda"
        else None,
    }
    model = None
    if device == "cuda":
        torch.cuda.empty_cache()
    return queries @ docs.T, info
