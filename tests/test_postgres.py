"""Real PostgreSQL tests. Never fall back to DATABASE_URL or SQLite."""

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Base, News, User

pytestmark = pytest.mark.integration


@pytest.fixture
def migrated_connection():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a separate PostgreSQL 17 test database")
    Settings(database_url=url, _env_file=None)
    schema = f"test_{uuid4().hex}"
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            version = int(connection.scalar(text("SHOW server_version_num")))
            assert 170000 <= version < 180000, "Integration tests require PostgreSQL 17"
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET search_path TO "{schema}", public'))
            connection.commit()
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            try:
                command.upgrade(config, "head")
                connection.dialect.default_schema_name = schema
                yield connection, config
            finally:
                connection.rollback()
                connection.execute(text("SET search_path TO public"))
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
                connection.commit()
    finally:
        engine.dispose()


@pytest.fixture
def postgres_session(migrated_connection):
    connection, _ = migrated_connection
    with Session(bind=connection) as session:
        yield session


def make_news(**overrides):
    values = dict(
        title="Синтетическая новость",
        text="Описание",
        source="synthetic",
        url=f"https://example.test/{uuid4()}",
        published_at=datetime(2026, 10, 21, 12, tzinfo=UTC),
    )
    values.update(overrides)
    return News(**values)


def test_migration_matches_models_and_can_be_reversed(migrated_connection):
    connection, config = migrated_connection
    assert connection.scalar(text("SELECT extversion FROM pg_extension WHERE extname='vector'"))
    context = MigrationContext.configure(connection, opts={"compare_type": True})
    assert compare_metadata(context, Base.metadata) == []
    connection.commit()
    command.downgrade(config, "base")
    assert "news" not in inspect(connection).get_table_names()
    assert "users" not in inspect(connection).get_table_names()
    connection.commit()
    command.upgrade(config, "head")
    assert {"news", "users"} <= set(inspect(connection).get_table_names())


def test_models_roundtrip_defaults_jsonb_and_timezone(postgres_session):
    news = make_news()
    user = User(
        synthetic_company_id="company-001",
        display_name="Анна",
        role="analyst",
        context={"industries": ["экономика"], "nested": {"value": 1}},
    )
    postgres_session.add_all([news, user])
    postgres_session.commit()
    postgres_session.expire_all()
    assert isinstance(news.id, UUID)
    assert news.published_at == datetime(2026, 10, 21, 12, tzinfo=UTC)
    assert user.context["nested"] == {"value": 1}
    assert isinstance(user.id, UUID)


def test_url_must_be_unique(postgres_session):
    postgres_session.add(make_news(url="https://example.test/duplicate"))
    postgres_session.commit()
    postgres_session.add(make_news(url="https://example.test/duplicate"))
    with pytest.raises(IntegrityError):
        postgres_session.commit()
    postgres_session.rollback()


def test_simplify_migration_preserves_news_and_can_restore_legacy_schema(migrated_connection):
    connection, config = migrated_connection
    command.downgrade(config, "0001")
    item_id = uuid4()
    connection.execute(
        text(
            "INSERT INTO news (id, title, text, source, url, published_at, content_kind) "
            "VALUES (:id, 'Старая запись', 'Описание', 'synthetic', :url, now(), 'summary')"
        ),
        {"id": item_id, "url": f"https://example.test/{item_id}"},
    )
    connection.commit()
    command.upgrade(config, "head")
    assert {column["name"] for column in inspect(connection).get_columns("news")} == {
        "id",
        "title",
        "text",
        "source",
        "url",
        "published_at",
    }
    assert connection.scalar(select(News.title).where(News.id == item_id)) == "Старая запись"
    connection.commit()
    command.downgrade(config, "0001")
    assert (
        connection.scalar(text("SELECT content_kind FROM news WHERE id = :id"), {"id": item_id})
        == "summary"
    )
    connection.commit()
    command.upgrade(config, "head")


def test_api_with_real_database(client, postgres_session):
    from app.db.session import get_session
    from app.main import app

    def override_session():
        yield postgres_session

    app.dependency_overrides[get_session] = override_session
    now = datetime.now(UTC)
    postgres_session.add_all(
        [
            make_news(title="Старая", published_at=now - timedelta(days=1)),
            make_news(title="Новая", published_at=now),
            User(synthetic_company_id="company-001", display_name="Анна", role="analyst"),
        ]
    )
    postgres_session.commit()
    assert client.get("/health").status_code == 200
    first = client.get("/news?limit=1").json()
    second = client.get("/news?limit=1&offset=1").json()
    assert first[0]["title"] == "Новая"
    assert second[0]["title"] == "Старая"
    assert client.get("/dev/users").json()[0]["display_name"] == "Анна"
