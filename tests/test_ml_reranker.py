"""Backend provenance, full input retention and reranking without loading ML weights."""

import copy
import json
from types import SimpleNamespace

import pytest

from app.ml.backend import fingerprint
from app.ml.reranker import CONTEXT_TOKENS, QwenScorer, build_pairs, rerank


def fixture():
    profile = {
        "profile_hash": "fixture",
        "selected_company_id": "U_1",
        "recipient_role": "CEO",
        "companies": [
            {"synthetic_u": "U_1", "industry": "Машиностроение"},
            {"synthetic_u": "U_2", "industry": "Выращивание зерновых"},
        ],
        "limitations": ["Нет реальных наименований и направления торговли"],
    }
    news = [
        {"id": f"uuid-{i}", "title": f"Заголовок {i}", "text": f"Начало {i}. " * 700 + f"Хвост {i}"}
        for i in range(7)
    ]
    candidates = [
        {
            "news_id": row["id"],
            "rank": i + 1,
            "cosine_score": 1 - i / 10,
            "matched_company_ids": ["U_2"],
            "profile_evidence_paths": ["/companies/1/industry"],
        }
        for i, row in enumerate(news)
    ]
    retrieval = {
        "status": "ready",
        "profile_hash": "fixture",
        "ranking_method": "cosine",
        "candidates": candidates,
        "items": candidates[:5],
        "index": {
            "identity": {
                "news": [
                    {
                        "id": row["id"],
                        "text_hash": fingerprint({"title": row["title"], "text": row["text"]}),
                    }
                    for row in news
                ]
            }
        },
    }
    return profile, retrieval, news


def test_pairs_use_selected_entity_full_news_and_are_independent_of_role():
    profile, retrieval, news = fixture()
    pairs = build_pairs(profile, retrieval, news)
    assert len(pairs) == len(news)
    assert all(row["text"] in pair for row, pair in zip(news, pairs, strict=True))
    query = json.loads(pairs[0].split("<Query>: ")[1].split("\n<Document>:")[0])
    assert query["selected_company"]["synthetic_u"] == "U_1"
    assert "matched_group_members" not in query
    assert "Выращивание зерновых" not in pairs[0]
    profile["recipient_role"] = "CFO"
    assert build_pairs(profile, retrieval, news) == pairs


@pytest.mark.parametrize("change", ["profile", "text", "duplicate_news", "duplicate_candidate"])
def test_reranker_rejects_different_or_ambiguous_snapshot(change):
    profile, retrieval, news = fixture()
    if change == "profile":
        profile["profile_hash"] = "changed"
    elif change == "text":
        news[0]["text"] += " Изменился исходник"
    elif change == "duplicate_news":
        news.append(news[0])
    else:
        retrieval["candidates"].append(retrieval["candidates"][0])
    with pytest.raises(ValueError):
        build_pairs(profile, retrieval, news)


def test_reranking_preserves_uuid_cosine_and_input_with_at_most_five_results():
    profile, retrieval, news = fixture()
    before = copy.deepcopy(retrieval)
    scores = [0.1, 0.2, 0.3, 0.4, 0.5, 0.9, 0.9]
    scorer = SimpleNamespace(
        fingerprint="test-scorer", score=lambda pairs: (scores, {"pair_count": len(pairs)})
    )
    result = rerank(profile, retrieval, news, scorer)
    assert retrieval == before
    assert result["items"][0]["news_id"] == news[5]["id"]
    assert result["items"][1]["news_id"] == news[6]["id"]
    assert len(result["items"]) == 5 and len(result["candidates"]) == 7
    assert result["items"][0]["retrieval_rank"] == 6
    assert result["items"][0]["cosine_score"] == retrieval["candidates"][5]["cosine_score"]
    assert result["items"][0]["matched_company_ids"] == ["U_1"]
    assert result["items"][0]["cosine_matched_company_ids"] == ["U_2"]


@pytest.mark.parametrize("scores", [[float("nan")] * 7, [1.01] * 7, [-0.1] * 7, [0.5]])
def test_bad_scorer_output_stops_instead_of_returning_misleading_ranking(scores):
    profile, retrieval, news = fixture()
    scorer = SimpleNamespace(fingerprint="test", score=lambda _: (scores, {}))
    with pytest.raises(ValueError, match="Invalid reranker scores"):
        rerank(profile, retrieval, news, scorer)


def test_empty_retrieval_does_not_request_scores():
    profile, retrieval, news = fixture()
    retrieval.update(status="empty", candidates=[], items=[])
    assert rerank(profile, retrieval, news, object())["reranker"]["pair_count"] == 0


def test_reranker_context_check_retains_supported_maximum_and_rejects_overflow():
    scorer = object.__new__(QwenScorer)
    scorer.tokenizer = SimpleNamespace(
        encode=lambda pair, add_special_tokens: SimpleNamespace(ids=[1] * int(pair))
    )
    assert len(scorer.tokenize([str(CONTEXT_TOKENS)])[0]) == CONTEXT_TOKENS
    with pytest.raises(ValueError, match="not truncated"):
        scorer.tokenize([str(CONTEXT_TOKENS + 1)])


def test_activity_ablation_changes_query_representation_without_cutting_news():
    profile, retrieval, news = fixture()
    pairs = build_pairs(profile, retrieval, news, query_mode="activity")
    assert all(row["text"] in pair for row, pair in zip(news, pairs, strict=True))
    assert "<Query>: Машиностроение\n<Document>:" in pairs[0]
    assert "Выращивание зерновых" not in pairs[0]
    with pytest.raises(ValueError):
        build_pairs(profile, retrieval, news, query_mode="unknown")
