"""Missing credentials are a recoverable setup error, not a failed ML algorithm."""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.ml import bridge
from app.ml.errors import LLMNotConfiguredError
from app.ml.settings import PipelineSettings
from app.workers import digest as worker


@pytest.mark.parametrize("key", [None, "", "   "])
def test_worker_rejects_missing_key_before_loading_models(monkeypatch, key):
    monkeypatch.setenv("ML_GENERATE", "true")
    if key is None:
        monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    else:
        monkeypatch.setenv("ALFA_LLM_API_KEY", key)
    pipeline = Mock(side_effect=AssertionError("must not load models or access DB"))
    monkeypatch.setattr(bridge, "run_for_company", pipeline)
    with pytest.raises(bridge.MLJobError) as error:
        worker.run_issue(object(), "fixture", "CEO", datetime.now(UTC))
    assert error.value.as_dict() == {
        "code": "LLM_NOT_CONFIGURED",
        "stage": "generation",
        "retryable": True,
    }
    pipeline.assert_not_called()


@pytest.mark.parametrize("generate,key", [(False, None), (True, "fixture-only-not-real")])
def test_configured_or_retrieval_only_worker_keeps_same_pipeline(monkeypatch, generate, key):
    monkeypatch.setenv("ML_GENERATE", str(generate).lower())
    monkeypatch.setenv("ALFA_LLM_API_KEY", key or "")
    if not generate:
        # Retrieval-only must not start validating unused LLM configuration.
        monkeypatch.setenv("ALFA_LLM_MODEL", "unused-invalid-model")
    pipeline = Mock(return_value="result")
    monkeypatch.setattr(bridge, "run_for_company", pipeline)
    engine, cutoff = object(), datetime.now(UTC)
    assert worker.run_issue(engine, "fixture", "CFO", cutoff) == "result"
    assert pipeline.call_args.args[:3] == (engine, "fixture", "CFO")
    assert isinstance(pipeline.call_args.args[3], PipelineSettings)
    assert pipeline.call_args.args[3].generate is generate
    assert pipeline.call_args.kwargs == {"until": cutoff}


def test_followup_configuration_error_is_safe_and_retryable():
    result = worker.safe_error(LLMNotConfiguredError("private provider diagnostics"), "generation")
    assert result == {"code": "LLM_NOT_CONFIGURED", "stage": "generation", "retryable": True}
    assert "private" not in str(result)
