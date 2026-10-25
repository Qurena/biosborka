"""Content-addressed cache for independently scored profile/news pairs."""

import json
import math
import os
import tempfile
import time
from pathlib import Path

from app.ml.backend import fingerprint
from app.ml.errors import CacheNotReadyError


def validate_entry(entry, model_hash, pair_hash):
    if entry["model_hash"] != model_hash or entry["pair_hash"] != pair_hash:
        raise ValueError("Reranker cache provenance mismatch")
    score = entry["score"]
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise ValueError("Invalid cached reranker score")
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError("Invalid cached reranker score")
    count = entry["token_count"]
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError("Invalid cached token count")
    if entry.get("computed_with_verified_weights") is not True:
        raise ValueError("Reranker cache was not computed with verified weights")


def atomic_write(path, value):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix="score-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


class CachedScorer:
    def __init__(self, scorer, directory, allow_inference=True):
        self.scorer = scorer
        self.fingerprint = scorer.fingerprint
        self.query_mode = getattr(scorer, "query_mode", "facts")
        self.ranking_method = getattr(scorer, "ranking_method", "cosine_then_qwen_reranker")
        self.directory = Path(directory) / self.fingerprint
        self.directory.mkdir(parents=True, exist_ok=True)
        self.allow_inference = allow_inference

    def build_pairs(self, profile, retrieval, news):
        from app.ml.reranker import build_pairs

        builder = getattr(self.scorer, "build_pairs", None)
        return (
            builder(profile, retrieval, news)
            if builder is not None
            else build_pairs(profile, retrieval, news, self.query_mode)
        )

    def score(self, pairs):
        started = time.perf_counter()
        keys = [fingerprint(pair) for pair in pairs]
        unique = dict(zip(keys, pairs, strict=True))
        entries, missing = {}, {}
        for key, pair in unique.items():
            path = self.directory / f"{key}.json"
            if path.exists():
                entry = json.loads(path.read_text(encoding="utf-8"))
                validate_entry(entry, self.fingerprint, key)
                entries[key] = entry
            else:
                missing[key] = pair
        fresh = {}
        if missing:
            if not self.allow_inference:
                raise CacheNotReadyError(f"{len(missing)} news pairs need ML worker preparation")
            scores, fresh = self.scorer.score(list(missing.values()))
            lengths = fresh["pair_token_lengths"]
            if len(scores) != len(missing) or len(lengths) != len(missing):
                raise ValueError("Reranker returned an incomplete score batch")
            batch = {}
            for key, score, count in zip(missing, scores, lengths, strict=True):
                entry = {
                    "model_hash": self.fingerprint,
                    "pair_hash": key,
                    "score": score,
                    "token_count": count,
                    "computed_with_verified_weights": fresh.get("weights_verified", False),
                }
                validate_entry(entry, self.fingerprint, key)
                batch[key] = entry
            for key, entry in batch.items():
                atomic_write(self.directory / f"{key}.json", entry)
            entries.update(batch)
        return [entries[key]["score"] for key in keys], {
            "configuration": self.scorer.configuration,
            "fingerprint": self.fingerprint,
            "input_hash": fingerprint(pairs),
            "pair_count": len(pairs),
            "pair_token_lengths": [entries[key]["token_count"] for key in keys],
            "weights_loaded": bool(missing),
            "weights_verified_this_run": bool(missing),
            "score_provenance": "computed_with_verified_weights",
            "seconds": time.perf_counter() - started,
            "new_pair_scoring_seconds": fresh.get("seconds", 0),
            "projection_reference_sample_max_error": fresh.get(
                "projection_reference_sample_max_error"
            ),
            "cache": {
                "unique_pairs": len(unique),
                "hits": len(unique) - len(missing),
                "misses": len(missing),
                "duplicate_pairs": len(pairs) - len(unique),
            },
        }
