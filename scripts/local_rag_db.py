"""Manage an isolated Windows PostgreSQL 17 sandbox; no service or global PATH changes."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import tarfile
from pathlib import Path

import httpx
from psycopg import connect, sql

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "postgres17"
BIN = ROOT / "data" / "tools" / "postgres17" / "postgres-lite-win32-x64" / "bin"
CLUSTER = STATE / "cluster"
PORT = 55432
BUNDLE_URL = (
    "https://github.com/boomship/postgres-vector-embedded/releases/download/"
    "v0.2.2/postgres-lite-win32-x64.tar.gz"
)
BUNDLE_SHA256 = "0c02282569100ba939e66e2fd0dd7904b9ce7c761df4207953dbd99e6cc3f026"
DATABASES = ("alpha_hack_rag", "alpha_hack_test")


def run_tool(name: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    # A server can inherit pipe handles from pg_ctl on Windows. A regular log
    # file lets the launcher exit without waiting for the server to close a pipe.
    STATE.mkdir(parents=True, exist_ok=True)
    log_path = STATE / f"tool-{name}.log"
    with log_path.open("wb") as output:
        result = subprocess.run(
            [str(BIN / f"{name}.exe"), *args],
            check=False,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    result.stdout = log_path.read_text(encoding="utf-8", errors="replace")
    if check and result.returncode:
        raise RuntimeError(f"{name} failed; inspect {log_path.relative_to(ROOT)}")
    return result


def install_binaries() -> None:
    archive = ROOT / "data" / "downloads" / "postgres17-pgvector-v0.2.2.tar.gz"
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        with httpx.stream("GET", BUNDLE_URL, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            with archive.open("wb") as output:
                for chunk in response.iter_bytes():
                    output.write(chunk)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != BUNDLE_SHA256:
        raise RuntimeError("PostgreSQL archive checksum mismatch")
    if not (BIN / "postgres.exe").exists():
        BIN.parent.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive) as bundle:
            bundle.extractall(BIN.parent.parent, filter="data")
    if "17." not in run_tool("postgres", "--version").stdout:
        raise RuntimeError("Expected PostgreSQL 17 binaries")


def start() -> None:
    if not (CLUSTER / "PG_VERSION").exists():
        raise RuntimeError("Run setup before start")
    if run_tool("pg_ctl", "status", "-D", str(CLUSTER), check=False).returncode == 0:
        return
    result = run_tool("pg_ctl", "start", "-D", str(CLUSTER), "-l", str(STATE / "server.log"), "-w")
    if result.returncode:
        raise RuntimeError("PostgreSQL failed to start; inspect data/postgres17/server.log")


def setup() -> None:
    if os.name != "nt":
        raise RuntimeError("This portable bootstrap is for Windows; see README for other systems")
    STATE.mkdir(parents=True, exist_ok=True)
    install_binaries()
    secret_path = STATE / "credentials.json"
    if secret_path.exists():
        credentials = json.loads(secret_path.read_text(encoding="utf-8"))
    else:
        if CLUSTER.exists():
            raise RuntimeError(
                "Existing cluster without sandbox credentials; refusing to replace it"
            )
        credentials = {"admin": secrets.token_hex(24), "app": secrets.token_hex(24)}
        secret_path.write_text(json.dumps(credentials), encoding="utf-8")
    if not (CLUSTER / "PG_VERSION").exists():
        password_file = STATE / "init-password.txt"
        try:
            password_file.write_text(credentials["admin"], encoding="utf-8")
            run_tool(
                "initdb",
                "-D",
                str(CLUSTER),
                "-U",
                "postgres",
                "--encoding=UTF8",
                "--locale=C",
                "--auth=scram-sha-256",
                f"--pwfile={password_file}",
            )
        finally:
            password_file.unlink(missing_ok=True)
        with (CLUSTER / "postgresql.conf").open("a", encoding="utf-8") as config:
            config.write(
                f"\nlisten_addresses = '127.0.0.1'\nport = {PORT}\n"
                "max_connections = 30\nshared_buffers = '128MB'\n"
            )
    start()
    admin = dict(host="127.0.0.1", port=PORT, user="postgres", password=credentials["admin"])
    with connect(**admin, dbname="postgres", autocommit=True) as connection:
        if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname='vlad_local'").fetchone():
            connection.execute(
                sql.SQL("CREATE ROLE vlad_local LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB").format(
                    sql.Literal(credentials["app"])
                )
            )
        for database in DATABASES:
            if not connection.execute(
                "SELECT 1 FROM pg_database WHERE datname=%s", (database,)
            ).fetchone():
                connection.execute(
                    sql.SQL("CREATE DATABASE {} OWNER vlad_local").format(sql.Identifier(database))
                )
    for database in DATABASES:
        with connect(**admin, dbname=database, autocommit=True) as connection:
            connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
    env_path = ROOT / ".env"
    app_url = f"postgresql+psycopg://vlad_local:{credentials['app']}@127.0.0.1:{PORT}/"
    expected = {"DATABASE_URL": app_url + DATABASES[0], "TEST_DATABASE_URL": app_url + DATABASES[1]}
    if env_path.exists():
        from dotenv import dotenv_values

        current = dotenv_values(env_path)
        if any(current.get(key) != value for key, value in expected.items()):
            raise RuntimeError("Existing .env uses another database; refusing to overwrite it")
    else:
        env_path.write_text(
            "\n".join(f"{key}={value}" for key, value in expected.items())
            + "\nAPP_ENV=development\n",
            encoding="utf-8",
        )
    print(f"Ready: PostgreSQL 17 + pgvector at 127.0.0.1:{PORT}")
    print("Databases: alpha_hack_rag (experiments), alpha_hack_test (automated tests)")
    print("Connection strings saved to ignored .env; credentials are not printed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "start", "stop", "status"))
    args = parser.parse_args()
    if args.action == "setup":
        setup()
    elif args.action == "start":
        start()
        print("PostgreSQL sandbox is running")
    elif args.action == "stop":
        run_tool("pg_ctl", "stop", "-D", str(CLUSTER), "-m", "fast", "-w")
        print("PostgreSQL sandbox stopped; data preserved")
    else:
        result = run_tool("pg_ctl", "status", "-D", str(CLUSTER), check=False)
        print(result.stdout.strip())
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
