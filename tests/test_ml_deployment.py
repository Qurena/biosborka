"""The same configuration and pipeline are used for local and server execution."""

import copy
import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from pydantic import ValidationError

from app.ml.check_llm import check_endpoint
from app.ml.settings import LLMSettings, PipelineSettings


def test_default_model_preparation_requires_only_rosberta(tmp_path, monkeypatch, capsys):
    from app.ml import prepare_models

    monkeypatch.delenv("ML_RERANKER", raising=False)
    monkeypatch.setattr(sys, "argv", ["prepare_models", "--models-dir", str(tmp_path)])
    monkeypatch.setattr(
        prepare_models,
        "Encoder",
        lambda directory: SimpleNamespace(
            directory=directory, configuration={"weights_sha256": "fixture-checksum"}
        ),
    )
    calls = []
    monkeypatch.setattr(prepare_models, "prepare", lambda *args: calls.append(args))

    def unexpected_scorer(*args, **kwargs):
        raise AssertionError("Default deployment must not prepare a reranker")

    monkeypatch.setattr(prepare_models, "make_scorer", unexpected_scorer)
    prepare_models.main()
    assert len(calls) == 1 and calls[0][0] == tmp_path / "rosberta"
    assert calls[0][1] == "ai-forever/ru-en-RoSBERTa"
    assert json.loads(capsys.readouterr().out)["reranker"] == "none"


def test_endpoint_changes_do_not_change_model_or_expose_secrets(monkeypatch):
    monkeypatch.setenv("ALFA_LLM_API_KEY", "fixture-secret-not-a-real-key")
    monkeypatch.setenv("ALFA_LLM_MODEL", "google/gemma-4-26b-a4b-it")
    official = LLMSettings(base_url="https://api.alfahack-gateway26.ru/v1/")
    local = LLMSettings(base_url="http://127.0.0.1:8081/v1", context_tokens=8704)
    assert official.model == local.model
    assert official.base_url.endswith("/v1")
    assert "fixture-secret-not-a-real-key" not in repr(official)
    assert local.context_tokens == 8704
    with pytest.raises(ValidationError):
        LLMSettings(base_url="https://user:secret@example.test/v1")
    with pytest.raises(ValidationError):
        LLMSettings(model="unapproved-generative-model")
    with pytest.raises(ValidationError):
        LLMSettings(followup_model="unapproved-generative-model")


def test_preflight_requires_both_configured_models():
    configuration = LLMSettings(
        model="deepseek/deepseek-v4.1-flash",
        followup_model="moonshotai/kimi-k2.6",
        api_key="fixture-secret",
    )
    for available, expected in [
        ([configuration.model], "unavailable"),
        ([configuration.model, configuration.followup_model], "ready"),
    ]:
        with httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"data": [{"id": x} for x in available]})
            )
        ) as client:
            result = check_endpoint(configuration, client)
        assert result["status"] == expected
        assert result["missing_models"] == (
            [configuration.followup_model] if expected == "unavailable" else []
        )


def test_api_preflight_authenticates_without_sending_news():
    configuration = LLMSettings(api_key="fixture-secret", base_url="https://fixture.test/v1")
    requests = []

    def handle(request):
        requests.append(request)
        assert request.method == "GET" and request.url.path == "/v1/models"
        assert request.headers["Authorization"] == "Bearer fixture-secret"
        assert not request.content
        return httpx.Response(200, json={"data": [{"id": configuration.model}]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert check_endpoint(configuration, client)["status"] == "ready"
    assert len(requests) == 1
    for code in (401, 429, 504):
        with httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(code))
        ) as client:
            assert check_endpoint(configuration, client)["http_status"] == code


def test_missing_api_key_is_not_reported_as_working(monkeypatch):
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    with httpx.Client() as client:
        assert check_endpoint(LLMSettings(), client) == {
            "status": "not_configured",
            "reason": "MISSING_API_KEY",
        }


def test_single_pipeline_uses_full_corpus_and_shared_caches(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    from app.ml import pipeline

    class TestEncoder:
        fingerprint = "fixture-deployment"
        configuration = {"dimension": 1024}
        model = None

        def __init__(self, directory, device):
            pass

        def encode(self, texts, query=False):
            values = np.zeros((len(texts), 1024), dtype=np.float32)
            values[:, 0] = 1
            return values, [1] * len(texts)

    monkeypatch.setattr(pipeline, "Encoder", TestEncoder)
    profile = {
        "profile_hash": "fixture",
        "selected_company_id": "U_1",
        "companies": [{"synthetic_u": "U_1", "industry": "Топливо"}],
    }
    news = [{"id": f"n-{i:03}", "title": "Тест", "text": str(i)} for i in range(31)]
    saved = []
    options = PipelineSettings(cache_dir=tmp_path, reranker="none", generate=False)
    prepared = pipeline.run_pipeline(
        profile, news, options, on_progress=lambda value: saved.append(copy.deepcopy(value))
    )
    monkeypatch.setattr(
        TestEncoder, "encode", lambda *args, **kwargs: pytest.fail("Cache-only loaded encoder")
    )
    cached = pipeline.run_pipeline(profile, news, options.model_copy(update={"cache_only": True}))
    assert prepared["retrieval"]["items"] == cached["retrieval"]["items"]
    assert len(cached["retrieval"]["candidates"]) == 31
    assert len(saved) == 1
    assert cached["encoding_runtime"]["cache_misses"] == 0


def test_cli_delegates_to_shared_pipeline_and_process_env_wins(tmp_path, monkeypatch, capsys):
    from app.ml import __main__ as cli

    env = tmp_path / "runtime.env"
    env.write_text(
        "DATABASE_URL=postgresql+psycopg://localhost/fixture_test\n"
        "ML_DEVICE=cuda\nML_RERANKER=reranker4b\nML_GENERATE=true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/fixture_test")
    monkeypatch.setenv("ML_DEVICE", "cpu")
    monkeypatch.setenv("ML_RERANKER", "reranker06")
    monkeypatch.setenv("ML_GENERATE", "true")
    monkeypatch.setenv("ML_CACHE_ONLY", "false")
    output = tmp_path / "result.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "app.ml",
            "--env-file",
            str(env),
            "--company-id",
            "U_1",
            "--role",
            "CFO",
            "--output",
            str(output),
            "--no-generate",
        ],
    )
    monkeypatch.setattr(cli, "create_engine", lambda *args, **kwargs: MagicMock())
    monkeypatch.setattr(cli, "load_profile", lambda *args: {"selected_company_id": "U_1"})
    monkeypatch.setattr(cli, "load_news", lambda *args: [])
    calls = []

    def execute(profile, news, options, on_progress, context_tokens):
        calls.append(options)
        result = {"retrieval": {"candidates": [], "items": []}}
        on_progress(result)
        return result

    monkeypatch.setattr(cli, "run_pipeline", execute)
    cli.main()
    assert len(calls) == 1
    assert calls[0].device == "cpu" and calls[0].reranker == "reranker06"
    assert calls[0].generate is False
    assert json.loads(output.read_text())["retrieval"]["items"] == []
    assert json.loads(capsys.readouterr().out)["company_id"] == "U_1"
