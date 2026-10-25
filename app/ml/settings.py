"""Environment-only deployment differences for the shared ML pipeline."""

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MODELS = {
    "google/gemma-4-26b-a4b-it",
    "z-ai/glm-5.3-flash",
    "qwen/qwen3.6-35b-a3b",
    "deepseek/deepseek-v4.1-flash",
    "qwen/qwen3-vl-30b-a3b-instruct",
    "moonshotai/kimi-k2.6",
}


class LLMSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ALFA_LLM_", extra="ignore", hide_input_in_errors=True
    )

    base_url: str = "https://api.alfahack-gateway26.ru/v1"
    api_key: SecretStr | None = None
    model: str = "google/gemma-4-26b-a4b-it"
    followup_model: str | None = None
    context_tokens: PositiveInt | None = None

    @field_validator("model", "followup_model")
    @classmethod
    def require_allowed_model(cls, value):
        if value is not None and value not in MODELS:
            raise ValueError("Select an approved generative model")
        return value

    @field_validator("base_url")
    @classmethod
    def require_endpoint(cls, value):
        endpoint = urlsplit(value)
        if (
            endpoint.scheme not in {"http", "https"}
            or not endpoint.hostname
            or endpoint.username
            or endpoint.password
            or endpoint.query
            or endpoint.fragment
        ):
            raise ValueError("Use an HTTP(S) API base URL without credentials, query or fragment")
        return value.rstrip("/")


class PipelineSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ML_", extra="ignore")

    models_dir: Path = Path("data/models")
    cache_dir: Path = Path("data/ml-index")
    device: Literal["cpu", "cuda"] = "cpu"
    reranker: Literal["none", "reranker06", "reranker4b", "bge_m3", "mxbai_base"] = "mxbai_base"
    reranker_query_mode: Literal["facts", "activity", "business"] = "business"
    candidate_count: PositiveInt | None = None
    generation_candidate_count: int = Field(default=30, ge=5)
    generation_candidate_order: Literal["cosine", "reranker"] = "reranker"
    cache_only: bool = False
    generate: bool = False
    review: bool = False
