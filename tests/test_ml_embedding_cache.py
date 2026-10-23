"""Incremental indexing and model-free cache reads preserve full-text identity."""

import pytest

np = pytest.importorskip("numpy", reason="Requires optional ML test dependencies")

from app.ml.embedding_cache import CachedEncoder  # noqa: E402
from app.ml.errors import CacheNotReadyError  # noqa: E402
from app.ml.retriever import Encoder, build_index  # noqa: E402


class FixtureEncoder:
    fingerprint = "fixture"
    configuration = {"dimension": 1024}

    def __init__(self):
        self.calls = []

    def encode(self, texts, query=False):
        self.calls.append((list(texts), query))
        values = np.zeros((len(texts), 1024), dtype=np.float32)
        values[:, 1 if query else 0] = 1
        return values, [1] * len(texts)


def test_repeated_queries_use_cache_but_document_prefix_is_separate(tmp_path):
    base = FixtureEncoder()
    cached = CachedEncoder(base, tmp_path)
    first, _ = cached.encode(["same text", "same text"], query=True)
    second, _ = cached.encode(["same text"], query=True)
    document, _ = cached.encode(["same text"])
    assert np.array_equal(first[0], second[0])
    assert not np.array_equal(document[0], second[0])
    assert base.calls == [(["same text"], True), (["same text"], False)]


def test_added_news_encodes_only_new_text_and_changed_tail_invalidates_cache(tmp_path):
    base = FixtureEncoder()
    cached = CachedEncoder(base, tmp_path / "embeddings")
    news = [{"id": "one", "title": "Title", "text": "body"}]
    build_index(news, cached, tmp_path / "indexes")
    build_index(news, cached, tmp_path / "indexes")
    assert len(base.calls) == 1
    news.append({"id": "two", "title": "Second", "text": "new body"})
    build_index(news, cached, tmp_path / "indexes")
    assert base.calls[-1] == (["Second\nnew body"], False)
    news[0]["text"] += " changed tail"
    build_index(news, cached, tmp_path / "indexes")
    assert base.calls[-1] == (["Title\nbody changed tail"], False)


def test_existing_index_can_backfill_per_text_cache(tmp_path):
    base = FixtureEncoder()
    news = [{"id": "one", "title": "Title", "text": "body"}]
    build_index(news, base, tmp_path / "indexes")
    cached = CachedEncoder(base, tmp_path / "embeddings")
    build_index(news, cached, tmp_path / "indexes")
    assert cached.stats["backfilled_from_index"] == 1
    cached.encode(["Title\nbody"])
    assert len(base.calls) == 1


def test_cached_query_does_not_need_model_weights(tmp_path, monkeypatch):
    base = Encoder(tmp_path / "no_weights")
    assert base.model is None
    cached = CachedEncoder(base, tmp_path / "embeddings")
    vector = np.zeros((1, 1024), dtype=np.float32)
    vector[0, 0] = 1
    cached.remember(["cached query"], vector, [1], query=True)
    monkeypatch.setattr(base, "_load_model", lambda: pytest.fail("Weights must not load"))
    actual, counts = cached.encode(["cached query"], query=True)
    assert np.array_equal(actual, vector) and counts == [1]


def test_corrupt_cached_vector_is_rejected(tmp_path):
    cached = CachedEncoder(FixtureEncoder(), tmp_path)
    cached.encode(["text"])
    path, key = cached.path("text", False)
    np.savez(
        path,
        vector=np.full(1024, np.nan),
        chunks=np.array([1]),
        model=np.array(cached.fingerprint),
        input=np.array(key),
    )
    with pytest.raises(ValueError, match="cached embedding"):
        cached.encode(["text"])


def test_cache_only_caller_does_not_encode_a_new_query(tmp_path):
    base = FixtureEncoder()
    cached = CachedEncoder(base, tmp_path, allow_inference=False)
    with pytest.raises(CacheNotReadyError, match="1 embeddings"):
        cached.encode(["new query"], query=True)
    assert base.calls == []
