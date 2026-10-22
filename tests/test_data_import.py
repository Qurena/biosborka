"""Импорт очищенных CSV и демо-пользователи на настоящем PostgreSQL 17.

Нужен TEST_DATABASE_URL (см. README). Данные в тестах синтетические и выдуманные; тест на
полном наборе данных включается переменной CLEANED_CSV_DIR и иначе пропускается.
"""

# ruff: noqa: F811
import os
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.data_import import csv_import
from app.data_import.csv_import import (
    COMPANY_COLUMNS,
    LINK_COLUMNS,
    PAYMENT_COLUMNS,
    ImportDataError,
    import_all,
    import_companies,
    import_payments,
    import_person_links,
)
from app.data_import.demo_users import (
    DemoSeedError,
    demo_user_id,
    pick_demo_companies,
    seed_demo_users,
)
from app.db.models import Company, Payment, PersonCompanyLink, User
from tests.test_postgres import migrated_connection, postgres_session  # noqa: F401

pytestmark = pytest.mark.integration


def company_row(
    uid="U_1",
    *,
    okved="46.51",
    okved_name="Торговля оптовая",
    revenue="20000000000.0",
    cl_type="CLIENT",
    eco="Оптимизация",
    spark="",
    fts_country="",
    flags=("0.0",) * 9,
    group="group_1_sb",
    city="г. Москва",
    region="Москва",
):
    neg, rko, gar, loa, lea, dep, zpp, fts, fac = flags
    values = [
        uid, "КОММ_ОРГ", "ЧАСТНАЯ СОБСТВЕННОСТЬ", "16-25", eco, okved, okved_name, neg,
        "16-100", spark, cl_type, rko, gar, loa, lea, dep, zpp, fts, fts_country, fac,
        revenue, group, city, region,
    ]  # fmt: skip
    return ";".join(quote(v) for v in values)


def quote(value: str) -> str:
    if any(ch in value for ch in ';"\n'):
        return '"' + value.replace('"', '""') + '"'
    return value


def write_csv(path: Path, columns, rows) -> Path:
    path.write_text("\n".join([";".join(columns), *rows]) + "\n", encoding="utf-8")
    return path


def companies_csv(tmp_path, rows, name="companies.csv"):
    return write_csv(tmp_path / name, COMPANY_COLUMNS, rows)


def count(connection, model) -> int:
    return connection.scalar(select(func.count()).select_from(model))


@pytest.fixture
def conn(migrated_connection):
    connection, _ = migrated_connection
    yield connection
    connection.rollback()


# --- companies ----------------------------------------------------------------------


def test_companies_are_imported_with_types_nulls_and_special_characters(conn, tmp_path):
    rows = [
        company_row(
            "U_1",
            okved_name='Торговля; "оптовая", с запятой',
            city='Мск "Юг"',
            flags=("1.0", "1.0", "0.0", "1.0", "0.0", "0.0", "1.0", "1.0", "0.0"),
            fts_country="КИТАЙ",
            spark="101-250",
        ),
        company_row("U_2", eco="", revenue="136493.0"),
    ]
    result = import_companies(conn, companies_csv(tmp_path, rows))
    assert (result.rows_in_file, result.inserted, result.skipped_existing) == (2, 2, 0)

    first = conn.execute(select(Company).where(Company.synthetic_u == "U_1")).one()
    assert first.mainokved_name == 'Торговля; "оптовая", с запятой'
    assert first.city == 'Мск "Юг"'
    assert (first.negativemark, first.cl_product_rko_mark, first.cl_product_gar_mark) == (
        True, True, False,
    )  # fmt: skip
    assert first.cl_product_loa_mark is True and first.factoring_mark is False
    assert first.fts_flag is True and first.fts_country_name == "КИТАЙ"
    assert first.amount_workers_spark_gradation == "101-250"
    assert first.revenue_company == Decimal("20000000000.00")

    second = conn.execute(select(Company).where(Company.synthetic_u == "U_2")).one()
    assert second.eco_mark_label is None
    assert second.amount_workers_spark_gradation is None and second.fts_country_name is None
    assert second.revenue_company == Decimal("136493.00")


def test_companies_import_is_idempotent_and_never_overwrites(conn, tmp_path):
    path = companies_csv(tmp_path, [company_row("U_1", region="Москва")])
    assert import_companies(conn, path).inserted == 1
    changed = companies_csv(tmp_path, [company_row("U_1", region="Другой"), company_row("U_2")])
    result = import_companies(conn, changed)
    assert (result.rows_in_file, result.inserted, result.skipped_existing) == (2, 1, 1)
    assert conn.scalar(select(Company.region).where(Company.synthetic_u == "U_1")) == "Москва"


def test_quarantined_company_id_is_rejected_and_nothing_is_written(conn, tmp_path):
    path = companies_csv(tmp_path, [company_row("U_1"), company_row("U_428697")])
    with pytest.raises(ImportDataError, match="U_428697"):
        import_companies(conn, path)
    conn.rollback()
    assert count(conn, Company) == 0


def test_duplicate_company_ids_in_file_are_rejected(conn, tmp_path):
    path = companies_csv(tmp_path, [company_row("U_1"), company_row("U_1", region="Другой")])
    with pytest.raises(ImportDataError, match="повторяющихся"):
        import_companies(conn, path)


def test_wrong_header_is_rejected_before_database_work(conn, tmp_path):
    path = write_csv(tmp_path / "x.csv", ["SYNTHETIC_U", "OTHER"], ["U_1;2"])
    with pytest.raises(ImportDataError, match="шапка"):
        import_companies(conn, path)


def test_comma_delimited_file_is_rejected(conn, tmp_path):
    path = tmp_path / "comma.csv"
    path.write_text(",".join(COMPANY_COLUMNS) + "\n", encoding="utf-8")
    with pytest.raises(ImportDataError):
        import_companies(conn, path)


@pytest.mark.parametrize("bad_flag", ["2.0", "-1.0", "да"])
def test_non_binary_flags_are_rejected(conn, tmp_path, bad_flag):
    flags = (bad_flag,) + ("0.0",) * 8
    path = companies_csv(tmp_path, [company_row("U_1", flags=flags)])
    with pytest.raises(ImportDataError):
        import_companies(conn, path)


def test_non_numeric_revenue_is_rejected(conn, tmp_path):
    path = companies_csv(tmp_path, [company_row("U_1", revenue="много")])
    with pytest.raises(ImportDataError):
        import_companies(conn, path)


def test_utf8_bom_in_header_is_tolerated(conn, tmp_path):
    path = tmp_path / "bom.csv"
    path.write_text(
        "﻿" + ";".join(COMPANY_COLUMNS) + "\n" + company_row("U_1") + "\n", encoding="utf-8"
    )
    # BOM допускается в шапке при проверке, но COPY сохранит его в первой колонке заголовка,
    # который пропускается как HEADER: данные при этом читаются корректно.
    assert import_companies(conn, path).inserted == 1


# --- payments -----------------------------------------------------------------------


def test_payments_import_without_foreign_keys_to_companies(conn, tmp_path):
    path = write_csv(
        tmp_path / "p.csv",
        PAYMENT_COLUMNS,
        ["U_25835;U_144100;16157000.0;981", "U_9104;U_344945;26000.0;21", "U_5;U_5;1.0;1"],
    )
    result = import_payments(conn, path)
    assert result.inserted == 3 and count(conn, Company) == 0
    row = conn.execute(select(Payment).where(Payment.beneficiary == "U_25835")).one()
    assert (row.payer, row.pay_amt, row.pay_cnt) == ("U_144100", Decimal("16157000.00"), 981)


def test_payments_idempotent_and_directional(conn, tmp_path):
    path = write_csv(tmp_path / "p.csv", PAYMENT_COLUMNS, ["U_1;U_2;10.0;1", "U_2;U_1;20.0;2"])
    assert import_payments(conn, path).inserted == 2  # A->B и B->A — разные связи
    assert import_payments(conn, path).inserted == 0
    assert count(conn, Payment) == 2


@pytest.mark.parametrize("quarantined_side", ["U_428697;U_1;1.0;1", "U_1;U_428697;1.0;1"])
def test_payments_with_quarantined_id_are_rejected(conn, tmp_path, quarantined_side):
    path = write_csv(tmp_path / "p.csv", PAYMENT_COLUMNS, ["U_2;U_3;1.0;1", quarantined_side])
    with pytest.raises(ImportDataError, match="U_428697"):
        import_payments(conn, path)


def test_duplicate_payment_pairs_in_file_are_rejected(conn, tmp_path):
    path = write_csv(tmp_path / "p.csv", PAYMENT_COLUMNS, ["U_1;U_2;10.0;1", "U_1;U_2;99.0;5"])
    with pytest.raises(ImportDataError, match="повторяющихся"):
        import_payments(conn, path)


@pytest.mark.parametrize("row", ["U_1;U_2;-5.0;1", "U_1;U_2;5.0;-1", "U_1;U_2;abc;1", "U_1;U_2;;1"])
def test_bad_payment_values_are_rejected(conn, tmp_path, row):
    path = write_csv(tmp_path / "p.csv", PAYMENT_COLUMNS, [row])
    with pytest.raises(ImportDataError):
        import_payments(conn, path)


def test_large_payment_amounts_fit(conn, tmp_path):
    path = write_csv(tmp_path / "p.csv", PAYMENT_COLUMNS, ["U_1;U_2;1118581311000.0;124671"])
    import_payments(conn, path)
    row = conn.execute(select(Payment)).one()
    assert row.pay_amt == Decimal("1118581311000.00") and row.pay_cnt == 124671


# --- person links -------------------------------------------------------------------


def test_links_import_nullable_city_and_same_person_for_two_companies(conn, tmp_path):
    path = write_csv(
        tmp_path / "l.csv",
        LINK_COLUMNS,
        ['F_1;"Мск ""Юг""";МОСКОВСКИЙ;U_1', "F_1;Омск;СИБИРСКИЙ;U_2", "F_2;;;U_1"],
    )
    result = import_person_links(conn, path)
    assert result.inserted == 3
    rows = {
        (r.synthetic_f, r.synthetic_u): r for r in conn.execute(select(PersonCompanyLink)).all()
    }
    assert rows[("F_1", "U_1")].city_name == 'Мск "Юг"'
    assert rows[("F_2", "U_1")].city_name is None and rows[("F_2", "U_1")].rc_name is None
    assert import_person_links(conn, path).inserted == 0


def test_duplicate_links_and_quarantined_company_are_rejected(conn, tmp_path):
    dup = write_csv(tmp_path / "d.csv", LINK_COLUMNS, ["F_1;a;b;U_1", "F_1;c;d;U_1"])
    with pytest.raises(ImportDataError, match="повторяющихся"):
        import_person_links(conn, dup)
    bad = write_csv(tmp_path / "q.csv", LINK_COLUMNS, ["F_1;a;b;U_428697"])
    with pytest.raises(ImportDataError, match="U_428697"):
        import_person_links(conn, bad)


# --- import_all и транзакции ----------------------------------------------------------


def make_directory(tmp_path, *, bad_payments=False):
    write_csv(tmp_path / csv_import.COMPANIES_FILE, COMPANY_COLUMNS, [company_row("U_1")])
    payments = ["U_1;U_428697;1.0;1"] if bad_payments else ["U_1;U_2;5.0;2"]
    write_csv(tmp_path / csv_import.PAYMENTS_FILE, PAYMENT_COLUMNS, payments)
    write_csv(tmp_path / csv_import.LINKS_FILE, LINK_COLUMNS, ["F_1;Омск;СИБИРСКИЙ;U_1"])
    return tmp_path


def test_import_all_commits_data_permanently(conn, tmp_path):
    """Регрессия: COPY через драйвер терялся, если транзакция SQLAlchemy не была начата."""
    results = import_all(conn, make_directory(tmp_path))
    assert [r.table for r in results] == ["companies", "payments", "person_company_links"]
    conn.rollback()  # после commit внутри import_all откат не должен убрать данные
    assert (count(conn, Company), count(conn, Payment), count(conn, PersonCompanyLink)) == (1, 1, 1)


def test_failure_in_second_file_keeps_first_and_rolls_back_second(conn, tmp_path):
    directory = make_directory(tmp_path, bad_payments=True)
    with pytest.raises(ImportDataError):
        import_all(conn, directory)
    conn.rollback()
    assert count(conn, Company) == 1 and count(conn, Payment) == 0


def test_import_all_only_filter_unknown_and_missing_files(conn, tmp_path):
    directory = make_directory(tmp_path)
    results = import_all(conn, directory, only=["links"])
    assert [r.table for r in results] == ["person_company_links"]
    with pytest.raises(ValueError):
        import_all(conn, directory, only=["nope"])
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError):
        import_all(conn, empty)


def test_original_dirty_file_shape_is_rejected(conn, tmp_path):
    """Оригинальный файл с конфликтным ID не должен пройти под видом очищенного."""
    rows = [company_row("U_1")] + [company_row("U_428697", okved=f"4{i}.1") for i in range(3)]
    with pytest.raises(ImportDataError, match="карантине"):
        import_companies(conn, companies_csv(tmp_path, rows))


# --- демо-пользователи ----------------------------------------------------------------


def add_company(session, uid, *, okved, revenue, cl_type="CLIENT"):
    session.execute(
        text(
            "INSERT INTO companies (synthetic_u, org_type, okfs_name, company_age_years_gradation,"
            " mainokved_code, mainokved_name, negativemark, amount_workers_fns_gradation, cl_type,"
            " cl_product_rko_mark, cl_product_gar_mark, cl_product_loa_mark, cl_product_lea_mark,"
            " cl_product_dep_mark, cl_product_zpp_mark, fts_flag, factoring_mark, revenue_company,"
            " group_id, city, region) VALUES (:u, 'x', 'x', '0-3', :okved, 'x', false, 'x',"
            " :cl_type, false, false, false, false, false, false, false, false, :rev, 'g',"
            " 'c', 'r')"
        ),
        {"u": uid, "okved": okved, "cl_type": cl_type, "rev": revenue},
    )


def seed_companies(session):
    big = 20_000_000_000
    add_company(session, "U_a1", okved="46.71", revenue=big + 5)  # отрасль 46, лучшая
    add_company(session, "U_a2", okved="46.72", revenue=big + 1)
    add_company(session, "U_b", okved="42.99", revenue=big + 4)
    add_company(session, "U_c", okved="41.20", revenue=big + 3)
    add_company(session, "U_d", okved="45.31", revenue=big + 2)
    add_company(session, "U_e", okved="71.11", revenue=big + 1)  # пятая отрасль: вне выбора
    add_company(session, "U_prospect", okved="10.10", revenue=big * 10, cl_type="PROSPECT")
    add_company(session, "U_closed", okved="11.10", revenue=big * 20, cl_type="CLOSE_CLIENT")
    add_company(session, "U_exactly15", okved="20.10", revenue=15_000_000_000)
    add_company(session, "U_small", okved="21.10", revenue=1_000_000)


def test_demo_company_selection_rules(postgres_session):
    seed_companies(postgres_session)
    picked = [c.synthetic_u for c in pick_demo_companies(postgres_session)]
    assert picked == ["U_a1", "U_b", "U_c", "U_d"]  # по отраслям, без PROSPECT и ≤ 15 млрд


def test_seed_creates_five_demo_users_on_four_companies(postgres_session):
    seed_companies(postgres_session)
    users = seed_demo_users(postgres_session)
    postgres_session.commit()
    assert len(users) == 5
    assert {u.synthetic_company_id for u in users} == {"U_a1", "U_b", "U_c", "U_d"}
    assert [u.role for u in users].count("финансовый директор") == 2
    assert all(u.context["demo"] is True for u in users)
    same_company_roles = {u.role for u in users if u.synthetic_company_id == "U_a1"}
    assert same_company_roles == {"генеральный директор", "финансовый директор"}


def test_seed_is_idempotent_and_ids_are_stable(postgres_session):
    seed_companies(postgres_session)
    first = {u.id for u in seed_demo_users(postgres_session)}
    postgres_session.commit()
    second = {u.id for u in seed_demo_users(postgres_session)}
    postgres_session.commit()
    assert (
        first
        == second
        == {
            demo_user_id("U_a1", "генеральный директор"),
            demo_user_id("U_a1", "финансовый директор"),
            demo_user_id("U_b", "собственник"),
            demo_user_id("U_c", "генеральный директор"),
            demo_user_id("U_d", "финансовый директор"),
        }
    )
    assert postgres_session.scalar(select(func.count()).select_from(User)) == 5


def test_seed_updates_changed_fields_and_removes_stale_demo_users_only(postgres_session):
    seed_companies(postgres_session)
    seed_demo_users(postgres_session)
    postgres_session.add(
        User(synthetic_company_id="manual", display_name="Вручную", role="analyst", context={})
    )
    postgres_session.add(
        User(
            synthetic_company_id="U_gone",
            display_name="Устаревший демо",
            role="собственник",
            context={"demo": True},
        )
    )
    postgres_session.execute(
        text(
            "UPDATE users SET display_name='испорчено'"
            " WHERE role='собственник' AND synthetic_company_id='U_b'"
        )
    )
    postgres_session.commit()

    seed_demo_users(postgres_session)
    postgres_session.commit()
    names = set(postgres_session.scalars(select(User.display_name)))
    assert "Вручную" in names  # пользователь без пометки demo не тронут
    assert "Устаревший демо" not in names  # устаревший демо-пользователь удалён
    assert "испорчено" not in names  # изменённое поле возвращено
    assert postgres_session.scalar(select(func.count()).select_from(User)) == 6


def test_seed_without_companies_raises(postgres_session):
    with pytest.raises(DemoSeedError):
        seed_demo_users(postgres_session)


def test_seed_with_few_industries_creates_only_available_scenarios(postgres_session):
    add_company(postgres_session, "U_only", okved="46.71", revenue=30_000_000_000)
    users = seed_demo_users(postgres_session)
    assert {u.synthetic_company_id for u in users} == {"U_only"}
    assert len(users) == 2  # две роли первой компании; сценарии других отраслей пропущены


# --- полный набор данных (по желанию) -------------------------------------------------


@pytest.mark.skipif(
    not os.getenv("CLEANED_CSV_DIR"), reason="Set CLEANED_CSV_DIR to the 03_CLEANED_CSV directory"
)
def test_full_cleaned_dataset_matches_cleaning_report(conn):
    results = import_all(conn, Path(os.environ["CLEANED_CSV_DIR"]))
    assert [(r.table, r.rows_in_file, r.inserted) for r in results] == [
        ("companies", 85_513, 85_513),
        ("payments", 1_380_432, 1_380_432),
        ("person_company_links", 12_514, 12_514),
    ]
    big = conn.scalar(
        select(func.count()).select_from(Company).where(Company.revenue_company > 15_000_000_000)
    )
    assert big == 115
    assert (
        conn.scalar(
            select(func.count()).select_from(Company).where(Company.synthetic_u == "U_428697")
        )
        == 0
    )
    assert (
        conn.scalar(
            select(func.count())
            .select_from(Payment)
            .where((Payment.payer == "U_428697") | (Payment.beneficiary == "U_428697"))
        )
        == 0
    )
    seeded = seed_demo_users(Session(bind=conn))
    assert len(seeded) == 5
