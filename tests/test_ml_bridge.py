"""Protocol, grouping and grounding regressions for the backend ML bridge."""

import copy
import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from app.ml.backend import group_summary, normalize_news, read_news_jsonl
from app.ml.generation import (
    ModelOutputError,
    apply_review,
    build_request,
    build_review_request,
    complete_json,
    generate,
    generation_input,
    local_draft_schema,
    local_review_schema,
    validate_draft,
)


def test_group_revenue_uses_distinct_entities_and_preserves_missingness():
    def row(identifier, amount):
        return {
            "synthetic_u": identifier,
            "revenue_company": amount,
            "mainokved_code": "test",
            "mainokved_name": "Test fixture",
        }

    rows = [
        row("U_1", Decimal("14000000000.01")),
        row("U_2", Decimal("1000000000")),
        row("U_3", Decimal("1000")),
    ]
    result = group_summary(rows)
    assert result["known_revenue_2025_rub"] == "15000000000.01"
    assert result["large_business"] == "yes"
    assert result["missing_revenue_count"] == 1 and not result["revenue_complete"]
    assert group_summary(rows[1:])["large_business"] == "unknown"
    with pytest.raises(ValueError, match="Duplicate"):
        group_summary([rows[0], rows[0]])


def fixture_news():
    return {
        "id": str(uuid4()),
        "title": "Тестовый заголовок",
        "text": "Точная тестовая цитата.",
        "source": "fixture",
        "url": "https://example.test/news",
        "published_at": datetime(2026, 10, 22, 20, tzinfo=UTC),
    }


def test_backend_export_roundtrip_preserves_uuid_and_full_text(tmp_path):
    row = normalize_news(fixture_news())
    row["text"] += "\n" + "Длинный абзац. " * 800 + "Значимый хвост."
    path = tmp_path / "export.jsonl"
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    assert read_news_jsonl(path) == [row]
    path.write_text((json.dumps(row) + "\n") * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        read_news_jsonl(path)
    del row["id"]
    with pytest.raises(ValueError, match="six fields"):
        normalize_news(row)


def test_news_does_not_accept_naive_dates_or_extra_parser_fields():
    row = fixture_news()
    row["published_at"] = row["published_at"].replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone"):
        normalize_news(row)
    row = fixture_news()
    row["raw_metadata"] = {}
    with pytest.raises(ValueError, match="six fields"):
        normalize_news(row)


def generation_fixture():
    news = [normalize_news(fixture_news())]
    profile = {
        "selected_company_id": "U_1",
        "group_id": "group_fixture",
        "profile_hash": "fixture",
        "recipient_role": "CEO",
        "group": {"industries": [{"name": "Тестовая отрасль"}]},
        "financial_links": {},
        "limitations": ["Тестовая схема"],
        "companies": [{"synthetic_u": "U_1", "industry": "Тестовая отрасль"}],
    }
    retrieval = {
        "items": [
            {
                "news_id": news[0]["id"],
                "matched_company_ids": ["U_1"],
                "profile_evidence_paths": ["/companies/0/industry"],
            }
        ]
    }
    answer = {
        "cards": [
            {
                "news_id": news[0]["id"],
                "source_quote": news[0]["text"],
                "why_relevant": "Условное влияние в тесте.",
                "profile_evidence_paths": ["/companies/0/industry"],
                "risks": [],
                "opportunities": [],
                "checks": ["Проверить показатель"],
                "bank_position": None,
            }
        ]
    }
    return profile, retrieval, news, answer


def test_role_changes_generation_but_sources_and_full_context_are_the_same():
    profile, retrieval, news, _ = generation_fixture()
    ceo = build_request(profile, retrieval, news, "google/gemma-4-26b-a4b-it")
    profile["recipient_role"] = "CFO"
    cfo = build_request(profile, retrieval, news, "google/gemma-4-26b-a4b-it")
    assert ceo["messages"][0] != cfo["messages"][0]
    assert json.loads(ceo["messages"][1]["content"])["NEWS"] == news
    assert json.loads(cfo["messages"][1]["content"])["NEWS"] == news
    with pytest.raises(ValueError, match="allowlist"):
        build_request(profile, retrieval, news, "unapproved-model")


def test_missing_empty_bank_metadata_does_not_discard_generated_analysis():
    profile, retrieval, news, answer = generation_fixture()
    original = copy.deepcopy(answer)
    del answer["cards"][0]["bank_position"]
    assert validate_draft(answer, profile, retrieval, news) == original
    answer["cards"][0]["bank_position"] = "Неподтверждённая позиция банка"
    with pytest.raises(ValueError):
        validate_draft(answer, profile, retrieval, news)


def test_generation_rejects_changed_quotes_unknown_paths_and_bank_fabrication():
    profile, retrieval, news, answer = generation_fixture()
    assert len(validate_draft(answer, profile, retrieval, news)["cards"]) == 1
    answer["cards"][0]["source_quote"] = "Изменённый факт"
    with pytest.raises(ValueError, match="Quote"):
        validate_draft(answer, profile, retrieval, news)
    answer["cards"][0]["source_quote"] = news[0]["text"]
    answer["cards"][0]["profile_evidence_paths"] = ["/invented"]
    with pytest.raises(ValueError, match="Profile reference"):
        validate_draft(answer, profile, retrieval, news)
    answer["cards"][0]["profile_evidence_paths"] = ["/companies/0/industry"]
    answer["cards"][0]["bank_position"] = "Неподтверждённая позиция банка"
    with pytest.raises(ValueError):
        validate_draft(answer, profile, retrieval, news)


@pytest.mark.parametrize("problem", ["missing", "duplicate", "unknown", "string_boolean"])
def test_review_requires_one_strict_decision_per_draft_card(problem):
    _, _, _, draft = generation_fixture()
    decision = {"news_id": draft["cards"][0]["news_id"], "supported": False, "reason": "Нет связи"}
    decisions = [decision]
    if problem == "missing":
        decisions = []
    elif problem == "duplicate":
        decisions = [decision, decision]
    elif problem == "unknown":
        decision["news_id"] = str(uuid4())
    else:
        decision["supported"] = "false"
    with pytest.raises(ValueError):
        apply_review(draft, {"decisions": decisions})


def test_generation_returns_only_supported_cards_and_preserves_rejection_trace(monkeypatch):
    profile, retrieval, news, draft = generation_fixture()
    original_client = httpx.Client
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            value = draft
        else:
            assert body["messages"][:2] == calls[0]["messages"]
            assert json.loads(body["messages"][2]["content"]) == draft
            value = {
                "decisions": [
                    {
                        "news_id": news[0]["id"],
                        "supported": False,
                        "reason": "Допуск другой компании не является допуском группы.",
                    }
                ]
            }
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(value)},
                    }
                ]
            },
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original_client(**kwargs, transport=httpx.MockTransport(respond)),
    )
    result = generate(
        profile, retrieval, news, base_url="http://model.test/v1", api_key="fixture", review=True
    )
    assert len(calls) == 2 and result["cards"] == []
    assert result["verification"]["draft"] == draft
    assert len(result["verification"]["rejected"]) == 1
    assert result["verification"]["independent_validation"] is False


def test_local_context_overflow_prevents_completion_without_truncation():
    paths = []

    def respond(request):
        paths.append(request.url.path)
        if request.url.path == "/apply-template":
            assert json.loads(request.content)["messages"][0]["content"] == "full input"
            return httpx.Response(200, json={"prompt": "full input"})
        return httpx.Response(200, json={"tokens": list(range(10))})

    request = {"messages": [{"role": "user", "content": "full input"}], "max_tokens": 5}
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ValueError, match="15 tokens"):
            complete_json(client, "http://model.test/v1", request, context_tokens=14)
    assert paths == ["/apply-template", "/tokenize"]


def test_generation_and_review_leave_output_budget_to_provider():
    profile, retrieval, news, draft = generation_fixture()
    request = build_request(profile, retrieval, news, "qwen/qwen3.6-35b-a3b")
    review = build_review_request(request, draft)
    for body in [request, review]:
        assert "max_tokens" not in body and "max_completion_tokens" not in body


def test_local_completion_without_output_limit_still_checks_full_input():
    paths = []

    def respond(request):
        paths.append(request.url.path)
        if request.url.path == "/apply-template":
            return httpx.Response(200, json={"prompt": "full input"})
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"tokens": list(range(10))})
        assert "max_tokens" not in json.loads(request.content)
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}
        )

    request = {"messages": [{"role": "user", "content": "full input"}]}
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert complete_json(client, "http://model.test/v1", request, context_tokens=11) == (
            {},
            None,
        )
        with pytest.raises(ValueError, match="10 tokens"):
            complete_json(client, "http://model.test/v1", request, context_tokens=10)
    assert paths.count("/v1/chat/completions") == 1


def test_review_can_keep_supported_card():
    _, _, _, draft = generation_fixture()
    result = apply_review(
        draft,
        {
            "decisions": [
                {
                    "news_id": draft["cards"][0]["news_id"],
                    "supported": True,
                    "reason": "Связь подтверждена тестовыми данными.",
                }
            ]
        },
    )
    assert result["cards"] == draft["cards"] and result["rejected"] == []


def test_generation_context_does_not_inherit_other_members_industries_or_payments():
    profile, retrieval, news, _ = generation_fixture()
    profile["companies"].append({"synthetic_u": "U_2", "industry": "Чужая отрасль"})
    profile["group"]["industries"].append({"name": "Чужая отрасль"})
    value = generation_input(profile, retrieval, news)
    assert "Чужая отрасль" not in json.dumps(value, ensure_ascii=False)
    assert "/group" not in value["facts"]
    profile["financial_links"]["covered_company_ids"] = ["U_1", "U_2"]
    with pytest.raises(ValueError, match="Financial context"):
        generation_input(profile, retrieval, news)


def test_generation_rejects_legacy_group_member_retrieval():
    profile, retrieval, news, _ = generation_fixture()
    retrieval["items"][0]["matched_company_ids"] = ["U_2"]
    with pytest.raises(ValueError, match="Group-member retrieval"):
        generation_input(profile, retrieval, news)


def test_invalid_generated_output_is_preserved_for_diagnostics(monkeypatch):
    import app.ml.generation as generation

    profile, retrieval, news, draft = generation_fixture()
    draft["cards"][0]["source_quote"] = "Изменённая моделью цитата"
    monkeypatch.setattr(generation, "complete_json", lambda *args: (draft, {"fixture": True}))
    with pytest.raises(ModelOutputError) as caught:
        generate(profile, retrieval, news, api_key="fixture")
    assert caught.value.output == draft
    assert caught.value.stage == "generation"
    assert caught.value.usage == {"fixture": True}


def test_no_candidates_skips_model_without_api_credentials(monkeypatch):
    profile, retrieval, news, _ = generation_fixture()
    retrieval["items"] = []
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: pytest.fail("Unexpected model request"))
    result = generate(profile, retrieval, news)
    assert result["cards"] == [] and result["model"] is None
    assert result["generation_status"] == "skipped_no_candidates"
    assert result["ai_generated"] is False


def test_default_generation_makes_one_call_without_demanding_proven_company_effect(monkeypatch):
    import app.ml.generation as generation

    profile, retrieval, news, draft = generation_fixture()
    calls = []

    def complete(*args):
        calls.append(args)
        return draft, {"fixture": True}

    monkeypatch.setattr(generation, "complete_json", complete)
    result = generate(profile, retrieval, news, api_key="fixture")
    assert len(calls) == 1 and result["cards"] == draft["cards"]
    assert result["verification"]["method"] == "source_and_reference_validation"
    assert result["interpretation_level"] == "sector_context_with_conditional_company_scenarios"


def test_local_schema_does_not_allow_foreign_uuid_or_quote_from_another_news():
    jsonschema = pytest.importorskip("jsonschema")
    profile, retrieval, news, draft = generation_fixture()
    second = {
        **news[0],
        "id": str(uuid4()),
        "title": "Другая новость",
        "text": "Другой точный факт.",
    }
    news.append(second)
    retrieval["items"].append({**retrieval["items"][0], "news_id": second["id"]})
    schema = local_draft_schema(profile, retrieval, news)
    jsonschema.validate(draft, schema)
    wrong_quote = copy.deepcopy(draft)
    wrong_quote["cards"][0]["source_quote"] = second["text"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(wrong_quote, schema)
    wrong_id = copy.deepcopy(draft)
    wrong_id["cards"][0]["news_id"] = str(uuid4())
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(wrong_id, schema)


def test_local_review_schema_requires_string_reason_and_every_decision():
    jsonschema = pytest.importorskip("jsonschema")
    _, _, _, draft = generation_fixture()
    schema = local_review_schema(draft)
    decision = {"news_id": draft["cards"][0]["news_id"], "supported": True, "reason": "Проверено"}
    jsonschema.validate({"decisions": [decision]}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"decisions": [{**decision, "reason": None}]}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"decisions": []}, schema)
