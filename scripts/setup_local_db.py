"""Prepare this project's local PostgreSQL 17 databases without printing passwords.

Run after starting PostgreSQL 17 on port 5433:
    uv run python scripts/setup_local_db.py
"""

import getpass
import secrets
from pathlib import Path

import psycopg
from dotenv import dotenv_values, set_key
from psycopg import sql
from sqlalchemy.engine import URL, make_url

HOST = "localhost"
PORT = 5433
ROLE = "alpha_hack"
DATABASES = ("alpha_hack", "alpha_hack_test")
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def main() -> None:
    password = secrets.token_urlsafe(32)
    existing_url = dotenv_values(ENV_PATH).get("DATABASE_URL")
    if existing_url:
        parsed = make_url(existing_url)
        if (
            parsed.host in {"localhost", "127.0.0.1"}
            and parsed.port == PORT
            and parsed.username == ROLE
            and parsed.database == DATABASES[0]
            and parsed.password
            and parsed.password != "change-me"
        ):
            password = parsed.password

    admin = dict(host=HOST, port=PORT, user=getpass.getuser(), connect_timeout=5)
    with psycopg.connect(**admin, dbname="postgres", autocommit=True) as connection:
        if not 170000 <= connection.info.server_version < 180000:
            raise RuntimeError("Expected PostgreSQL 17 on localhost:5433")
        role_exists = connection.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,)
        ).fetchone()
        if role_exists:
            # Reuse credentials, never reset an existing role's password silently.
            with psycopg.connect(
                host=HOST,
                port=PORT,
                user=ROLE,
                password=password,
                dbname="postgres",
                connect_timeout=5,
            ):
                pass
        else:
            connection.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(ROLE), sql.Literal(password)
                )
            )

        # Save credentials before creating databases so a partial run is recoverable.
        ENV_PATH.touch(mode=0o600, exist_ok=True)
        ENV_PATH.chmod(0o600)
        for name, database in zip(("DATABASE_URL", "TEST_DATABASE_URL"), DATABASES, strict=True):
            url = URL.create(
                "postgresql+psycopg",
                username=ROLE,
                password=password,
                host=HOST,
                port=PORT,
                database=database,
            )
            set_key(ENV_PATH, name, url.render_as_string(hide_password=False))
        set_key(ENV_PATH, "APP_ENV", "development")

        for database in DATABASES:
            exists = connection.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (database,)
            ).fetchone()
            if not exists:
                connection.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(database), sql.Identifier(ROLE)
                    )
                )
            with psycopg.connect(**admin, dbname=database, autocommit=True) as db:
                db.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")

    print("Local PostgreSQL 17: localhost:5433")
    print("Databases ready: alpha_hack, alpha_hack_test; pgvector enabled.")
    print("Credentials saved in .env (password is not printed).")
    print("Next: uv run alembic upgrade head")


if __name__ == "__main__":
    main()
