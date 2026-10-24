"""Integration settings, separate from ML configuration and private .env."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DigestSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DIGEST_", extra="ignore")
    demo_enabled: bool = True
    cookie_secure: bool = False
    session_hours: int = Field(default=8, ge=1, le=72)
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://testserver",
    ]
    lease_seconds: int = Field(default=1800, ge=10, le=7200)
    poll_seconds: float = Field(default=2, ge=0.1, le=60)


@lru_cache
def get_digest_settings() -> DigestSettings:
    return DigestSettings()
