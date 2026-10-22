"""Вымышленные демонстрационные данные для жюри (sample_data/) и их генератор."""

# ruff: noqa: F811
import csv
import importlib.util
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.data_import import csv_import
from app.data_import.csv_import import (
    COMPANY_COLUMNS,
    LINK_COLUMNS,
    PAYMENT_COLUMNS,
    QUARANTINED_ID,
    import_all,
)
from app.data_import.demo_users import seed_demo_users
from app.db.models import Company, Payment, PersonCompanyLink, User
from tests.test_postgres import migrated_connection, postgres_session  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample_data"
FILES = {
    csv_import.COMPANIES_FILE: COMPANY_COLUMNS,
    csv_import.PAYMENTS_FILE: PAYMENT_COLUMNS,
    csv_import.LINKS_FILE: LINK_COLUMNS,
}


def rows(name):
    with (SAMPLE / name).open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter=";"))


def load_generator():
    spec = importlib.util.spec_from_file_location(
        "make_sample_data", ROOT / "scripts" / "make_sample_data.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- без базы данных --------------------------------------------------------------------


@pytest.mark.parametrize("name, columns", FILES.items())
def test_sample_files_exist_with_exact_headers(name, columns):
    with (SAMPLE / name).open(encoding="utf-8") as file:
        assert file.readline().rstrip("\n").split(";") == columns


def test_sample_files_use_ids_that_cannot_collide_with_real_data():
    ids = {r["SYNTHETIC_U"] for r in rows(csv_import.COMPANIES_FILE)}
    assert all(i.startswith("U_9") and len(i) == 7 for i in ids)
    assert QUARANTINED_ID not in ids
    assert {r["SYNTHETIC_F"][:3] for r in rows(csv_import.LINKS_FILE)} == {"F_9"}


def test_sample_covers_the_edge_cases_the_real_data_has():
    companies = rows(csv_import.COMPANIES_FILE)
    assert {r["CL_TYPE"] for r in companies} == {"CLIENT", "CLOSE_CLIENT", "PROSPECT"}
    assert any(Decimal(r["REVENUE_COMPANY"]) == 1000 for r in companies)  # заглушка выручки
    payments = rows(csv_import.PAYMENTS_FILE)
    assert any(r["PAYER"] == r["BENEFICIARY"] for r in payments)  # перевод себе
    known = {r["SYNTHETIC_U"] for r in companies}
    assert any(r["PAYER"] not in known or r["BENEFICIARY"] not in known for r in payments)
    links = rows(csv_import.LINKS_FILE)
    assert any(not r["CITY_NAME"] for r in links)  # пустой город
    assert any(r["SYNTHETIC_U"] not in known for r in links)  # компания вне таблицы
    assert len({r["SYNTHETIC_F"] for r in links}) < len(links)  # физлицо с несколькими компаниями


def test_sample_payment_keys_are_unique_and_flags_binary():
    pairs = [(r["BENEFICIARY"], r["PAYER"]) for r in rows(csv_import.PAYMENTS_FILE)]
    assert len(pairs) == len(set(pairs))
    for r in rows(csv_import.COMPANIES_FILE):
        for column in csv_import.BOOLEAN_COLUMNS:
            assert r[column] in {"0.0", "1.0"}


def test_generator_reproduces_committed_files_byte_for_byte(tmp_path, monkeypatch):
    generator = load_generator()
    monkeypatch.setattr(generator, "OUT", tmp_path)
    generator.main()
    for name in FILES:
        generated = (tmp_path / name).read_bytes()
        # git autocrlf на Windows может превратить LF в CRLF
        committed = (SAMPLE / name).read_bytes().replace(b"\r\n", b"\n")
        assert generated == committed, name


def test_sample_files_are_not_ignored_by_git():
    import shutil
    import subprocess

    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("нет git или это не клон репозитория (например, архив без .git)")
    result = subprocess.run(
        ["git", "check-ignore", "-q", f"sample_data/{csv_import.COMPANIES_FILE}"],
        cwd=ROOT,
        capture_output=True,
    )
    assert result.returncode == 1  # 1 = не игнорируется


# --- на настоящем PostgreSQL ------------------------------------------------------------


@pytest.mark.integration
def test_sample_imports_and_seeds_demo_users(migrated_connection):
    connection, _ = migrated_connection
    results = import_all(connection, SAMPLE)
    assert [(r.table, r.rows_in_file, r.inserted) for r in results] == [
        ("companies", 12, 12),
        ("payments", 14, 14),
        ("person_company_links", 8, 8),
    ]
    assert connection.scalar(select(func.count()).select_from(Company)) == 12
    assert connection.scalar(select(func.count()).select_from(Payment)) == 14
    assert connection.scalar(select(func.count()).select_from(PersonCompanyLink)) == 8

    from sqlalchemy.orm import Session

    with Session(bind=connection) as session:
        users = seed_demo_users(session)
        assert len(users) == 5
        assert {u.synthetic_company_id for u in users} == {
            "U_90001",
            "U_90003",
            "U_90004",
            "U_90006",
        }
        assert session.scalar(select(func.count()).select_from(User)) == 5


@pytest.mark.integration
def test_sample_reimport_is_idempotent(migrated_connection):
    connection, _ = migrated_connection
    import_all(connection, SAMPLE)
    again = import_all(connection, SAMPLE)
    assert [r.inserted for r in again] == [0, 0, 0]
