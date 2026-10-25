"""Native model protocols preserve provenance and cache-compatible pair inputs."""

import json
from types import SimpleNamespace

import pytest
from test_ml_reranker import fixture

from app.ml.alternative_rerankers import AlternativeScorer
from app.ml.reranker import build_pairs, rerank
from app.ml.score_cache import CachedScorer


def scorer_without_weights():
    scorer = object.__new__(AlternativeScorer)
    scorer.query_mode = "activity"
    scorer.model_key = "mxbai_base"
    scorer.context_tokens = 32768
    scorer.fingerprint = "native-fixture"
    scorer.ranking_method = "cosine_then_mxbai_base"
    scorer.configuration = {"fixture": True}
    return scorer


def test_native_pairs_keep_source_separators_and_reject_changed_corpus():
    profile, retrieval, news = fixture()
    scorer = scorer_without_weights()
    pairs = scorer.build_pairs(profile, retrieval, news)
    query, document = json.loads(pairs[0])
    assert query == "Машиностроение"
    assert document == news[0]["title"] + "\n" + news[0]["text"]
    news[0]["text"] += "<Document>: different source"
    with pytest.raises(ValueError, match="corpus differs"):
        scorer.build_pairs(profile, retrieval, news)


def test_cached_native_protocol_roundtrip_uses_its_builder_and_keeps_model_identity(tmp_path):
    profile, retrieval, news = fixture()
    scorer = scorer_without_weights()

    def score(pairs):
        assert all(isinstance(json.loads(pair), list) for pair in pairs)
        return [i / 10 for i in range(len(pairs))], {
            "pair_token_lengths": [10] * len(pairs),
            "weights_verified": True,
        }

    scorer.score = score
    first = rerank(profile, retrieval, news, CachedScorer(scorer, tmp_path))
    scorer.score = lambda _: pytest.fail("Warm native cache must not run the model")
    second = rerank(profile, retrieval, news, CachedScorer(scorer, tmp_path, allow_inference=False))
    assert first["items"] == second["items"]
    assert first["ranking_method"] == "cosine_then_mxbai_base"
    assert first["items"][0]["news_id"] == news[-1]["id"]


def test_native_chat_requests_token_list_and_rejects_overflow_without_truncation():
    scorer = scorer_without_weights()

    def chat(messages, **kwargs):
        assert kwargs["return_dict"] is False
        assert messages[0]["role"] == "query" and messages[1]["role"] == "document"
        return [1] * int(messages[1]["content"])

    scorer.tokenizer = SimpleNamespace(apply_chat_template=chat)
    assert len(scorer.tokenize([json.dumps(["Отрасль", "32768"])])[0]) == 32768
    with pytest.raises(ValueError, match="not truncated"):
        scorer.tokenize([json.dumps(["Отрасль", "32769"])])


def test_business_representation_keeps_observed_industry_without_other_entities():
    profile, retrieval, news = fixture()
    pairs = build_pairs(profile, retrieval, news, "business")
    assert all(row["text"] in pair for row, pair in zip(news, pairs, strict=True))
    assert "Машиностроение" in pairs[0]
    assert "Выращивание зерновых" not in pairs[0]
    profile["recipient_role"] = "CFO"
    assert build_pairs(profile, retrieval, news, "business") == pairs


def test_cli_plan_uses_native_protocol_without_loading_weights(tmp_path, monkeypatch):
    from app.ml import reranker

    profile, retrieval, news = fixture()
    source, destination = tmp_path / "input.json", tmp_path / "plan.json"
    source.write_text(json.dumps({"profile": profile, "retrieval": retrieval, "news": news}))
    scorer = scorer_without_weights()

    def plan(pairs):
        assert all(
            json.loads(pair)[1] == row["title"] + "\n" + row["text"]
            for pair, row in zip(pairs, news, strict=True)
        )
        return {"weights_loaded": False, "pair_count": len(pairs)}

    scorer.plan = plan
    monkeypatch.setattr(reranker, "make_scorer", lambda *args: scorer)
    monkeypatch.setattr(
        "sys.argv",
        [
            "reranker",
            "--input",
            str(source),
            "--output",
            str(destination),
            "--model",
            "mxbai_base",
            "--plan-only",
        ],
    )
    reranker.main()
    result = json.loads(destination.read_text())
    assert result == {"weights_loaded": False, "pair_count": len(news)}
