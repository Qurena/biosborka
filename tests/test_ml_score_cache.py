"""Pair cache reuses only identical model/input and does not poison later runs."""

import json

import pytest

from app.ml.errors import CacheNotReadyError
from app.ml.score_cache import CachedScorer


class FixtureScorer:
    fingerprint = "fixture-model"
    query_mode = "activity"
    configuration = {"test": True}

    def __init__(self):
        self.calls = []

    def score(self, pairs):
        self.calls.append(list(pairs))
        return [0.25 + i * 0.1 for i in range(len(pairs))], {
            "pair_token_lengths": [len(pair) for pair in pairs],
            "weights_verified": True,
            "seconds": 1,
        }


def test_pair_cache_preserves_order_deduplicates_and_reuses_without_model(tmp_path):
    scorer = FixtureScorer()
    cache = CachedScorer(scorer, tmp_path)
    first, info = cache.score(["first", "second", "first"])
    assert first == [0.25, 0.35, 0.25]
    assert scorer.calls == [["first", "second"]]
    assert info["cache"]["duplicate_pairs"] == 1
    repeated, warm = cache.score(["second", "first"])
    assert repeated == [0.35, 0.25]
    assert len(scorer.calls) == 1
    assert warm["cache"]["hits"] == 2 and warm["weights_loaded"] is False


def test_changed_text_and_model_version_cannot_reuse_stale_scores(tmp_path):
    scorer = FixtureScorer()
    cache = CachedScorer(scorer, tmp_path)
    cache.score(["old text", "unchanged text"])
    cache.score(["new text", "unchanged text"])
    assert scorer.calls[-1] == ["new text"]
    scorer.fingerprint = "different-model-version"
    changed = CachedScorer(scorer, tmp_path)
    changed.score(["new text", "unchanged text"])
    assert scorer.calls[-1] == ["new text", "unchanged text"]


def test_corrupt_cache_is_rejected(tmp_path):
    cache = CachedScorer(FixtureScorer(), tmp_path)
    cache.score(["one pair"])
    path = next(cache.directory.glob("*.json"))
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["score"] = float("nan")
    path.write_text(json.dumps(entry), encoding="utf-8")
    with pytest.raises(ValueError, match="cached reranker score"):
        cache.score(["one pair"])


def test_invalid_new_batch_is_not_partially_written(tmp_path):
    scorer = FixtureScorer()
    scorer.score = lambda pairs: (
        [0.5, 1.5],
        {
            "pair_token_lengths": [1, 1],
            "weights_verified": True,
        },
    )
    cache = CachedScorer(scorer, tmp_path)
    with pytest.raises(ValueError):
        cache.score(["one pair", "another pair"])
    assert list(cache.directory.iterdir()) == []


def test_cache_only_caller_never_starts_a_model(tmp_path):
    scorer = FixtureScorer()
    cache = CachedScorer(scorer, tmp_path, allow_inference=False)
    with pytest.raises(CacheNotReadyError, match="1 news pairs"):
        cache.score(["new pair"])
    assert scorer.calls == []
