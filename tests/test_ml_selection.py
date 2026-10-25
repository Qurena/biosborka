"""Wider LLM input must preserve identity, final delivery size and chat focus."""

import copy
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.ml.delivery import digest_response
from app.ml.followup import build_followup_request
from app.ml.generation import build_request, validate_draft
from app.ml.selection import finalize_selection, generation_pool
from app.ml.settings import PipelineSettings

MODEL = "deepseek/deepseek-v4.1-flash"


@pytest.fixture
def selection_case():
    news = [
        {
            "id": f"00000000-0000-4000-8000-{i:012}",
            "title": f"Синтетическая новость {i}",
            "text": f"Тестовый источник {i}. " + "Сохранённый текст. " * 800 + f"Хвост {i}.",
            "source": "synthetic fixture",
            "url": f"https://example.test/news/{i}",
            "published_at": "2026-10-24T00:00:00Z",
        }
        for i in range(1, 13)
    ]
    profile = {
        "selected_company_id": "TEST_ENTITY",
        "profile_hash": "test-profile",
        "recipient_role": "OWNER",
        "companies": [{"synthetic_u": "TEST_ENTITY", "industry": "Тестовая отрасль"}],
        "financial_links": {"covered_company_ids": ["TEST_ENTITY"]},
        "limitations": ["Синтетическая проверка"],
    }
    candidates = [
        {
            "news_id": n["id"],
            "rank": i,
            "cosine_score": i / 12,
            "matched_company_ids": ["TEST_ENTITY"],
            "profile_evidence_paths": ["/companies/0/industry"],
        }
        for i, n in enumerate(news, 1)
    ]
    retrieval = {"items": candidates[:5], "candidates": candidates}
    card = {
        "news_id": news[-1]["id"],
        "source_quote": news[-1]["title"],
        "why_relevant": "Условная синтетическая связь.",
        "profile_evidence_paths": ["/companies/0/industry"],
        "risks": [],
        "opportunities": [],
        "checks": ["Тестовая проверка"],
        "bank_position": None,
    }
    digest = {
        "cards": [card],
        "profile_hash": profile["profile_hash"],
        "recipient_role": "OWNER",
        "generation_status": "completed",
    }
    return profile, retrieval, news, digest


def test_pool_prefilters_cosine_then_preserves_optional_reranker_order(selection_case):
    _, retrieval, news, _ = selection_case
    original = copy.deepcopy(retrieval)
    cosine = generation_pool(retrieval, 8, "cosine")
    reranked = generation_pool(retrieval, 8, "reranker")
    assert [i["news_id"] for i in cosine["items"]] == [n["id"] for n in news[4:]][::-1]
    assert [i["news_id"] for i in reranked["items"]] == [n["id"] for n in news[4:]]
    assert retrieval == original


def test_article_outside_old_top5_survives_delivery_and_becomes_chat_focus(selection_case):
    profile, retrieval, news, digest = selection_case
    pool = generation_pool(retrieval, 8)
    request = build_request(profile, pool, news, MODEL)
    supplied = json.loads(request["messages"][1]["content"])["NEWS"]
    assert len(supplied) == 8 and supplied[0] == news[-1]
    assert supplied[0]["text"].endswith("Хвост 12.")
    final = finalize_selection(profile, retrieval, pool, news, digest)
    snapshot = {
        "profile": profile,
        "retrieval": final,
        "news": news,
        "digest": digest,
        "generated_at": "2026-10-24T00:01:00Z",
    }
    wire = digest_response(snapshot)
    assert len(wire.items) == 5 and str(wire.items[0].news_id) == news[-1]["id"]
    assert wire.items[0].analysis is not None
    chat = build_followup_request(snapshot, "Что проверить?", [], MODEL, news_id=news[-1]["id"])
    context = json.loads(chat["messages"][1]["content"])
    assert context["SELECTED_NEWS"]["news_id"] == news[-1]["id"]
    assert len(context["NEWS"]) == 5 and news[-1] in context["NEWS"]
    assert set(n["id"] for n in context["NEWS"]) == {i["news_id"] for i in final["items"]}


def test_wider_input_does_not_authorize_articles_outside_it(selection_case):
    profile, retrieval, news, digest = selection_case
    pool = generation_pool(retrieval, 8)
    digest["cards"][0]["news_id"] = news[0]["id"]
    digest["cards"][0]["source_quote"] = news[0]["title"]
    with pytest.raises(ValueError, match="Unknown"):
        validate_draft({"cards": digest["cards"]}, profile, pool, news)
    with pytest.raises(ValueError, match="Unknown"):
        finalize_selection(profile, retrieval, pool, news, digest)


def test_pipeline_exposes_five_items_at_every_progress_stage(selection_case, monkeypatch):
    from app.ml import generation, pipeline, reranker

    profile, retrieval, news, digest = selection_case
    monkeypatch.setattr(pipeline, "Encoder", lambda *args: None)
    monkeypatch.setattr(
        pipeline,
        "CachedEncoder",
        lambda *a, **kw: SimpleNamespace(stats={}, encoder=SimpleNamespace(model=None)),
    )

    def retrieve(*args, **kwargs):
        assert kwargs["candidate_count"] == 8
        return copy.deepcopy(retrieval)

    monkeypatch.setattr(pipeline, "retrieve", retrieve)

    def complete(p, r, n, **kwargs):
        assert len(r["items"]) == 8 and n == news
        return copy.deepcopy(digest)

    monkeypatch.setattr(generation, "generate", complete)
    monkeypatch.delenv("ML_RERANKER", raising=False)
    monkeypatch.delenv("ML_GENERATION_CANDIDATE_ORDER", raising=False)

    def unexpected_scorer(*args, **kwargs):
        raise AssertionError("The default pipeline must not load reranker weights")

    monkeypatch.setattr(reranker, "make_scorer", unexpected_scorer)
    stages = []
    result = pipeline.run_pipeline(
        profile,
        news,
        PipelineSettings(generate=True, generation_candidate_count=8),
        on_progress=lambda s: stages.append(copy.deepcopy(s)),
    )
    assert len(stages) == 2 and all(len(s["retrieval"]["items"]) == 5 for s in stages)
    assert result["retrieval"]["items"][0]["news_id"] == news[-1]["id"]


def test_invalid_pool_configuration_and_duplicate_identity_are_rejected(selection_case):
    with pytest.raises(ValidationError):
        PipelineSettings(generation_candidate_count=4)
    _, retrieval, _, _ = selection_case
    retrieval["candidates"].append(copy.deepcopy(retrieval["candidates"][0]))
    with pytest.raises(ValueError, match="Duplicate"):
        generation_pool(retrieval)
