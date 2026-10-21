import pytest
from pydantic import ValidationError

from app.config import Settings


def test_settings_read_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/test")
    monkeypatch.setenv("APP_ENV", "production")
    settings = Settings(_env_file=None)
    assert settings.database_url == "postgresql+psycopg://localhost/test"
    assert settings.app_env == "production"


@pytest.mark.parametrize("url", ["sqlite:///test.db", "postgresql://localhost/test"])
def test_only_psycopg3_is_allowed(url):
    with pytest.raises(ValidationError):
        Settings(database_url=url, _env_file=None)


def test_database_url_is_required(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
