from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from app.db.models import News, User


def test_health_checks_database(client, db_session):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    assert str(db_session.execute.call_args.args[0]) == "SELECT 1"


@pytest.mark.parametrize("path", ["/health", "/news", "/dev/users"])
def test_database_failure_is_sanitized(client, db_session, path):
    error = OperationalError("SELECT secret", {}, Exception("password=secret"))
    db_session.execute.side_effect = error
    db_session.scalars.side_effect = error
    response = client.get(path)
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    assert "secret" not in response.text


@pytest.mark.parametrize("path", ["/news", "/dev/users"])
def test_empty_lists(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == []


def test_news_serializes_postgres_fields(client, db_session):
    item = News(
        id=uuid4(),
        title="Тестовая новость",
        text="Описание",
        source="synthetic",
        url="https://example.test/news/1",
        published_at=datetime(2026, 10, 21, tzinfo=UTC),
        fetched_at=datetime(2026, 10, 21, tzinfo=UTC),
        content_kind="summary",
        raw_metadata={"tags": ["экономика"]},
    )
    db_session.scalars.return_value.all.return_value = [item]
    response = client.get("/news?limit=1&offset=2")
    assert response.status_code == 200
    row = response.json()[0]
    assert row["id"] == str(item.id)
    assert row["raw_metadata"] == {"tags": ["экономика"]}
    assert row["content_kind"] == "summary"
    assert row["published_at"].endswith("Z")


def test_users_serializes_context(client, db_session):
    user = User(
        id=uuid4(),
        synthetic_company_id="company-001",
        display_name="Тестовый пользователь",
        role="analyst",
        context={"industries": ["retail"]},
    )
    db_session.scalars.return_value.all.return_value = [user]
    response = client.get("/dev/users")
    assert response.status_code == 200
    assert response.json()[0] == {
        "id": str(user.id),
        "synthetic_company_id": "company-001",
        "display_name": "Тестовый пользователь",
        "role": "analyst",
        "context": {"industries": ["retail"]},
    }


@pytest.mark.parametrize("path", ["/news", "/dev/users"])
@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "limit=oops"])
def test_invalid_pagination(client, db_session, path, query):
    assert client.get(f"{path}?{query}").status_code == 422
    db_session.scalars.assert_not_called()


def test_dev_users_disabled_in_production(client, db_session, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    assert client.get("/dev/users").status_code == 404
    db_session.scalars.assert_not_called()
