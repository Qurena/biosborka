"""Фикстуры старого банковского API. Импорт ленивый: тесты радара (tests/radar) работают
без SQLAlchemy и базы данных."""

from unittest.mock import MagicMock

import pytest


@pytest.fixture
def db_session():
    from sqlalchemy.orm import Session

    session = MagicMock(spec=Session)
    session.scalars.return_value.all.return_value = []
    return session


@pytest.fixture
def client(db_session, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import Settings, get_settings
    from app.db.session import get_session
    from app.main import app

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/alpha_hack_unit_test")
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    def override_session():
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
