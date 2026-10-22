"""Статические проверки Docker-конфигурации. Контейнеры не запускаются.

Тесты разбора compose пропускаются, если в системе нет docker CLI.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCKER = shutil.which("docker")
needs_docker = pytest.mark.skipif(DOCKER is None, reason="docker CLI не установлен")


def compose_config(
    env_extra: dict[str, str] | None, *, drop_password: bool = False, profile: str | None = None
):
    env = {k: v for k, v in os.environ.items() if k != "POSTGRES_PASSWORD"}
    if not drop_password:
        env["POSTGRES_PASSWORD"] = "test-password"
    env.update(env_extra or {})
    # Пустой --env-file: шаблон не должен зависеть от локального .env разработчика.
    with tempfile.TemporaryDirectory() as directory:
        empty_env = Path(directory) / "empty.env"
        empty_env.write_text("", encoding="utf-8")
        return subprocess.run(
            [
                DOCKER,
                "compose",
                *(["--profile", profile] if profile else []),
                "--env-file",
                str(empty_env),
                "config",
                "--format",
                "json",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )


@pytest.fixture(scope="module")
def config():
    if DOCKER is None:
        pytest.skip("docker CLI не установлен")
    result = compose_config(None)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@needs_docker
def test_expected_services(config):
    assert set(config["services"]) == {"postgres", "migrate", "api", "ingest"}


@needs_docker
def test_postgres_is_pgvector_17_with_healthcheck_and_volume(config):
    postgres = config["services"]["postgres"]
    assert postgres["image"] == "pgvector/pgvector:pg17"
    assert "pg_isready" in " ".join(postgres["healthcheck"]["test"])
    assert any(v["target"] == "/var/lib/postgresql/data" for v in postgres["volumes"])
    assert "postgres_data" in config["volumes"]


@needs_docker
def test_published_ports_are_bound_to_localhost_only(config):
    for name in ("postgres", "api"):
        for port in config["services"][name]["ports"]:
            assert port["host_ip"] == "127.0.0.1", f"{name}: {port}"
    assert {p["published"] for p in config["services"]["postgres"]["ports"]} == {"5433"}


@needs_docker
def test_startup_order_postgres_then_migrate_then_apps(config):
    services = config["services"]
    assert services["migrate"]["depends_on"]["postgres"]["condition"] == "service_healthy"
    for name in ("api", "ingest"):
        assert (
            services[name]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
        )


@needs_docker
def test_app_services_use_internal_database_host_and_same_image(config):
    for name in ("migrate", "api", "ingest"):
        service = config["services"][name]
        url = service["environment"]["DATABASE_URL"]
        assert url == "postgresql+psycopg://alpha_hack:test-password@postgres:5432/alpha_hack"
        assert service["image"] == "alpha-hack-app"
    assert config["services"]["migrate"]["restart"] == "no"


@needs_docker
def test_commands(config):
    services = config["services"]
    assert services["migrate"]["command"] == ["alembic", "upgrade", "head"]
    assert services["ingest"]["command"] == ["python", "-m", "app.parser.scheduler"]
    assert services["api"].get("command") is None  # запускается CMD из Dockerfile


@needs_docker
def test_ingest_interval_default_and_override():
    default = json.loads(compose_config(None).stdout)
    assert default["services"]["ingest"]["environment"]["INGEST_INTERVAL_MINUTES"] == "360"
    custom = json.loads(compose_config({"INGEST_INTERVAL_MINUTES": "15"}).stdout)
    assert custom["services"]["ingest"]["environment"]["INGEST_INTERVAL_MINUTES"] == "15"


@needs_docker
def test_compose_refuses_to_start_without_password():
    result = compose_config(None, drop_password=True)
    assert result.returncode != 0
    assert "POSTGRES_PASSWORD" in result.stderr


@needs_docker
def test_app_environment_defaults_to_development():
    config = json.loads(compose_config(None).stdout)
    assert config["services"]["api"]["environment"]["APP_ENV"] == "development"
    prod = json.loads(compose_config({"APP_ENV": "production"}).stdout)
    assert prod["services"]["api"]["environment"]["APP_ENV"] == "production"


def test_dockerfile_basics():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12" in text
    assert "uv sync --locked --no-dev" in text
    assert "USER appuser" in text
    assert "ghcr.io/astral-sh/uv:" in text and "uv:latest" not in text
    for forbidden in ("COPY .env", "COPY . ", "ADD ", "--no-verify"):
        assert forbidden not in text


def test_dockerignore_keeps_secrets_data_and_tests_out_of_image():
    entries = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert {".env", ".venv", ".git", "*.csv", "*.pdf", "tests"} <= entries


def test_init_sql_enables_pgvector_in_both_databases():
    sql = (ROOT / "docker" / "postgres" / "init" / "01-test-db-and-extensions.sql").read_text(
        encoding="utf-8"
    )
    assert sql.count("CREATE EXTENSION IF NOT EXISTS vector") == 2
    assert "CREATE DATABASE alpha_hack_test" in sql
    assert "\\connect alpha_hack_test" in sql


def test_env_example_has_password_placeholders_not_real_secrets():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "POSTGRES_PASSWORD=change-me" in text
    assert "DATABASE_URL=postgresql+psycopg://alpha_hack:change-me@" in text


def test_real_env_file_is_ignored_by_git():
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("нет git или это не клон репозитория (например, архив без .git)")
    result = subprocess.run(
        ["git", "check-ignore", ".env"], cwd=ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0


@needs_docker
def test_tools_service_is_opt_in_and_mounts_sample_data_read_only(config):
    assert "tools" not in config["services"]  # без --profile tools не запускается и не мешает
    tools = json.loads(compose_config(None, profile="tools").stdout)["services"]["tools"]
    assert tools["image"] == "alpha-hack-app"
    assert tools["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    data = next(v for v in tools["volumes"] if v["target"] == "/data")
    assert data["read_only"] is True
    assert data["source"].replace("\\", "/").endswith("sample_data")


@needs_docker
def test_tools_data_directory_can_be_overridden():
    custom = compose_config({"DATA_DIR": "/srv/real-data"}, profile="tools")
    volumes = json.loads(custom.stdout)["services"]["tools"]["volumes"]
    assert any(v["target"] == "/data" and "real-data" in v["source"] for v in volumes)
