"""Тесты импорта CSV и демо-пользователей, не требующие базы данных."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Boolean

from app.data_import import csv_import, demo_users
from app.data_import.csv_import import (
    BOOLEAN_COLUMNS,
    COMPANY_COLUMNS,
    LINK_COLUMNS,
    PAYMENT_COLUMNS,
    ImportDataError,
    ImportResult,
)
from app.data_import.demo_users import INDUSTRIES, SCENARIOS, DemoSeedError, demo_user_id
from app.db.models import Company, Payment, PersonCompanyLink


@pytest.mark.parametrize(
    "model, columns",
    [
        (Company, COMPANY_COLUMNS),
        (Payment, PAYMENT_COLUMNS),
        (PersonCompanyLink, LINK_COLUMNS),
    ],
)
def test_csv_columns_match_model_columns(model, columns):
    assert {c.lower() for c in columns} == {c.name for c in model.__table__.columns}
    assert len(columns) == len(set(columns))


def test_boolean_columns_are_exactly_the_boolean_model_columns():
    boolean_in_model = {c.name for c in Company.__table__.columns if isinstance(c.type, Boolean)}
    assert {c.lower() for c in BOOLEAN_COLUMNS} == boolean_in_model


def test_all_nine_csv_flags_present():
    assert len(BOOLEAN_COLUMNS) == 9 and set(BOOLEAN_COLUMNS) <= set(COMPANY_COLUMNS)


def test_quarantined_id_constant():
    assert csv_import.QUARANTINED_ID == "U_428697"


def test_header_check(tmp_path):
    good = tmp_path / "good.csv"
    good.write_text(";".join(PAYMENT_COLUMNS) + "\nU_1;U_2;1.0;1\n", encoding="utf-8")
    csv_import._check_header(good, PAYMENT_COLUMNS)

    crlf = tmp_path / "crlf.csv"
    crlf.write_bytes((";".join(PAYMENT_COLUMNS) + "\r\n").encode("utf-8"))
    csv_import._check_header(crlf, PAYMENT_COLUMNS)

    bom = tmp_path / "bom.csv"
    bom.write_text("﻿" + ";".join(PAYMENT_COLUMNS) + "\n", encoding="utf-8")
    csv_import._check_header(bom, PAYMENT_COLUMNS)

    for name, header in {
        "order": "PAYER;BENEFICIARY;PAY_AMT;PAY_CNT",
        "comma": "BENEFICIARY,PAYER,PAY_AMT,PAY_CNT",
        "extra": "BENEFICIARY;PAYER;PAY_AMT;PAY_CNT;X",
        "empty": "",
    }.items():
        bad = tmp_path / f"{name}.csv"
        bad.write_text(header + "\n", encoding="utf-8")
        with pytest.raises(ImportDataError):
            csv_import._check_header(bad, PAYMENT_COLUMNS)


def test_import_result_skipped_count():
    assert ImportResult("t", rows_in_file=10, inserted=4).skipped_existing == 6


@contextmanager
def fake_connect():
    yield MagicMock()


def patch_engine(monkeypatch):
    engine = MagicMock()
    engine.connect.side_effect = fake_connect
    monkeypatch.setattr(csv_import, "get_engine", lambda: engine)


def test_cli_success_prints_counts(monkeypatch, capsys):
    patch_engine(monkeypatch)
    monkeypatch.setattr(
        csv_import,
        "import_all",
        lambda connection, directory, only=None: [ImportResult("companies", 5, 3)],
    )
    assert csv_import.main(["--dir", "somewhere"]) == 0
    assert "companies: в файле=5 добавлено=3 уже_были=2" in capsys.readouterr().out


@pytest.mark.parametrize(
    "error", [ImportDataError("плохие данные"), FileNotFoundError("нет файла"), ValueError("x")]
)
def test_cli_reports_errors_with_exit_code_one(monkeypatch, capsys, error):
    patch_engine(monkeypatch)

    def fail(connection, directory, only=None):
        raise error

    monkeypatch.setattr(csv_import, "import_all", fail)
    assert csv_import.main(["--dir", "somewhere"]) == 1
    assert "ОШИБКА" in capsys.readouterr().out


def test_cli_passes_only_filter(monkeypatch):
    patch_engine(monkeypatch)
    seen = {}

    def spy(connection, directory, only=None):
        seen.update(directory=directory, only=only)
        return []

    monkeypatch.setattr(csv_import, "import_all", spy)
    csv_import.main(["--dir", "d", "--only", "payments", "--only", "links"])
    assert seen == {"directory": Path("d"), "only": ["payments", "links"]}


def test_cli_requires_dir():
    with pytest.raises(SystemExit):
        csv_import.main([])


# --- demo users ---------------------------------------------------------------------


def test_demo_user_ids_are_deterministic_and_distinct():
    assert demo_user_id("U_1", "собственник") == demo_user_id("U_1", "собственник")
    ids = {
        demo_user_id(u, r) for u in ("U_1", "U_2") for r in ("собственник", "финансовый директор")
    }
    assert len(ids) == 4


def test_scenarios_reference_existing_industries_and_cover_three_roles():
    assert all(0 <= index < INDUSTRIES for index, _ in SCENARIOS)
    assert {role for _, role in SCENARIOS} == {
        "генеральный директор",
        "финансовый директор",
        "собственник",
    }
    assert len(SCENARIOS) == len(set(SCENARIOS))  # нет одинаковых пар (компания, роль)


def test_large_business_threshold_is_strictly_greater_than_15_billion():
    assert demo_users.LARGE_BUSINESS_REVENUE == 15_000_000_000


def test_demo_cli_handles_missing_companies(monkeypatch, capsys):
    session = MagicMock()
    session.__enter__.return_value = session
    monkeypatch.setattr(demo_users, "Session", lambda engine: session)
    monkeypatch.setattr(demo_users, "get_engine", lambda: MagicMock())

    def fail(db):
        raise DemoSeedError("нет компаний")

    monkeypatch.setattr(demo_users, "seed_demo_users", fail)
    assert demo_users.main() == 1
    assert "ОШИБКА" in capsys.readouterr().out
    session.commit.assert_not_called()


def test_demo_cli_commits_on_success(monkeypatch, capsys):
    session = MagicMock()
    session.__enter__.return_value = session
    monkeypatch.setattr(demo_users, "Session", lambda engine: session)
    monkeypatch.setattr(demo_users, "get_engine", lambda: MagicMock())
    user = MagicMock(display_name="Демо-пользователь 1", role="собственник")
    user.synthetic_company_id = "U_1"
    monkeypatch.setattr(demo_users, "seed_demo_users", lambda db: [user])
    assert demo_users.main() == 0
    session.commit.assert_called_once()
    assert "Демо-пользователь 1" in capsys.readouterr().out
