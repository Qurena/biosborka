from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_session
from app.main import app


@pytest.fixture
def db_session():
    session = MagicMock(spec=Session)
    session.scalars.return_value.all.return_value = []
    return session


@pytest.fixture
def client(db_session, monkeypatch):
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
