"""Импорт очищенных CSV Альфа-Банка в PostgreSQL (``COPY`` + ``INSERT ... ON CONFLICT``).

Берутся только файлы из ``03_CLEANED_CSV`` (UTF-8, разделитель ``;``). Импорт защищается от
типичных ошибок: неверная шапка, повторы ключей внутри файла, значения флагов не 0/1 и —
главное — ``U_428697``: идентификатор с 12 разными компаниями находится в карантине и не
должен попадать в БД (оригинальные файлы из ``02_ORIGINALS`` поэтому будут отвергнуты).

Запуск::

    uv run python -m app.data_import.csv_import --dir /путь/к/03_CLEANED_CSV
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from pathlib import Path

import psycopg
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import get_engine

logger = logging.getLogger("app.data_import")

QUARANTINED_ID = "U_428697"
CHUNK_BYTES = 1024 * 1024

COMPANIES_FILE = "df_Uid_data_hack_clean.csv"
PAYMENTS_FILE = "df_Uid_payment_hack_clean.csv"
LINKS_FILE = "df_Fid_Uid_link_hack_clean.csv"

COMPANY_COLUMNS = [
    "SYNTHETIC_U", "ORG_TYPE", "OKFS_NAME", "COMPANY_AGE_YEARS_GRADATION", "ECO_MARK_LABEL",
    "MAINOKVED_CODE", "MAINOKVED_NAME", "NEGATIVEMARK", "AMOUNT_WORKERS_FNS_GRADATION",
    "AMOUNT_WORKERS_SPARK_GRADATION", "CL_TYPE", "CL_PRODUCT_RKO_MARK", "CL_PRODUCT_GAR_MARK",
    "CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK", "CL_PRODUCT_DEP_MARK", "CL_PRODUCT_ZPP_MARK",
    "FTS_FLAG", "FTS_COUNTRY_NAME", "FACTORING_MARK", "REVENUE_COMPANY", "GROUP_ID", "CITY",
    "REGION",
]  # fmt: skip
PAYMENT_COLUMNS = ["BENEFICIARY", "PAYER", "PAY_AMT", "PAY_CNT"]
LINK_COLUMNS = ["SYNTHETIC_F", "CITY_NAME", "RC_NAME", "SYNTHETIC_U"]

BOOLEAN_COLUMNS = [
    "NEGATIVEMARK", "CL_PRODUCT_RKO_MARK", "CL_PRODUCT_GAR_MARK", "CL_PRODUCT_LOA_MARK",
    "CL_PRODUCT_LEA_MARK", "CL_PRODUCT_DEP_MARK", "CL_PRODUCT_ZPP_MARK", "FTS_FLAG",
    "FACTORING_MARK",
]  # fmt: skip


class ImportDataError(ValueError):
    """Файл не прошёл проверку; в БД ничего не записано."""


@dataclass(frozen=True)
class ImportResult:
    table: str
    rows_in_file: int
    inserted: int

    @property
    def skipped_existing(self) -> int:
        return self.rows_in_file - self.inserted


def _driver_connection(connection: Connection) -> psycopg.Connection:
    return connection.connection.driver_connection  # type: ignore[return-value]


def _check_header(path: Path, expected: list[str]) -> None:
    with path.open(encoding="utf-8", newline="") as file:
        header = file.readline().rstrip("\r\n").lstrip("﻿")
    if header.split(";") != expected:
        raise ImportDataError(
            f"{path.name}: ожидалась шапка {';'.join(expected)!r}, получена {header!r}"
        )


def _copy_to_staging(cursor: psycopg.Cursor, path: Path, staging: str, columns: list[str]) -> int:
    column_sql = ", ".join(f"{column.lower()} text" for column in columns)
    # Явно pg_temp: не трогаем обычные таблицы; повторный импорт в той же транзакции возможен.
    cursor.execute(f"DROP TABLE IF EXISTS pg_temp.{staging}")
    cursor.execute(f"CREATE TEMP TABLE {staging} ({column_sql}) ON COMMIT DROP")
    copy_sql = f"COPY {staging} FROM STDIN WITH (FORMAT csv, HEADER true, DELIMITER ';', NULL '')"
    with path.open("rb") as file, cursor.copy(copy_sql) as copy:
        while chunk := file.read(CHUNK_BYTES):
            copy.write(chunk)
    cursor.execute(f"SELECT count(*) FROM {staging}")
    return cursor.fetchone()[0]


def _scalar(cursor: psycopg.Cursor, sql: str, params: tuple = ()) -> int:
    cursor.execute(sql, params)
    return cursor.fetchone()[0]


def _require_no_quarantined_id(cursor: psycopg.Cursor, staging: str, columns: list[str]) -> None:
    condition = " OR ".join(f"{column} = %s" for column in columns)
    found = _scalar(
        cursor,
        f"SELECT count(*) FROM {staging} WHERE {condition}",
        (QUARANTINED_ID,) * len(columns),
    )
    if found:
        raise ImportDataError(
            f"В файле {found} строк с {QUARANTINED_ID}: этот ID в карантине. "
            "Используйте очищенные CSV из 03_CLEANED_CSV, не оригиналы."
        )


def _require_unique(cursor: psycopg.Cursor, staging: str, key: str, label: str) -> None:
    duplicates = _scalar(
        cursor,
        f"SELECT count(*) FROM (SELECT 1 FROM {staging} GROUP BY {key} HAVING count(*) > 1) d",
    )
    if duplicates:
        raise ImportDataError(f"{label}: {duplicates} повторяющихся ключей ({key}) внутри файла")


def _run(
    connection: Connection, path: Path, columns: list[str], staging: str, body
) -> ImportResult:
    """Общая рамка: проверка шапки, COPY в staging, проверки, вставка, контроль."""
    path = Path(path)
    _check_header(path, columns)
    # Явно начинаем транзакцию SQLAlchemy: иначе connection.commit()/rollback() не затронут
    # операции, выполненные напрямую через драйвер (COPY), и данные потеряются.
    connection.exec_driver_sql("SELECT 1")
    raw = _driver_connection(connection)
    try:
        with raw.cursor() as cursor:
            rows = _copy_to_staging(cursor, path, staging, [c.lower() for c in columns])
            table, inserted = body(cursor, staging)
            cursor.execute(f"DROP TABLE IF EXISTS pg_temp.{staging}")
    except (psycopg.errors.DataError, psycopg.errors.IntegrityError) as exc:
        raise ImportDataError(f"{path.name}: некорректные данные: {exc}") from exc
    except DBAPIError as exc:
        raise ImportDataError(f"{path.name}: ошибка БД: {exc.orig}") from exc
    result = ImportResult(table=table, rows_in_file=rows, inserted=inserted)
    logger.info(
        "%s: в файле=%d добавлено=%d уже_были=%d",
        table, result.rows_in_file, result.inserted, result.skipped_existing,
    )  # fmt: skip
    return result


def import_companies(connection: Connection, path: Path) -> ImportResult:
    def body(cursor: psycopg.Cursor, staging: str) -> tuple[str, int]:
        _require_no_quarantined_id(cursor, staging, ["synthetic_u"])
        _require_unique(cursor, staging, "synthetic_u", "companies")
        for column in BOOLEAN_COLUMNS:
            bad = _scalar(
                cursor,
                f"SELECT count(*) FROM {staging} WHERE {column.lower()}::numeric NOT IN (0, 1)",
            )
            if bad:
                raise ImportDataError(f"companies: {bad} значений {column} не равны 0 или 1")
        booleans = {column.lower() for column in BOOLEAN_COLUMNS}
        columns = [column.lower() for column in COMPANY_COLUMNS]
        select_sql = ", ".join(
            f"({c}::numeric = 1)" if c in booleans
            else f"{c}::numeric(20,2)" if c == "revenue_company"
            else f"NULLIF({c}, '')" if c in {"eco_mark_label", "amount_workers_spark_gradation",
                                             "fts_country_name"}
            else c
            for c in columns
        )  # fmt: skip
        cursor.execute(
            f"INSERT INTO companies ({', '.join(columns)}) SELECT {select_sql} FROM {staging} "
            "ON CONFLICT (synthetic_u) DO NOTHING"
        )
        return "companies", cursor.rowcount

    return _run(connection, path, COMPANY_COLUMNS, "stg_companies", body)


def import_payments(connection: Connection, path: Path) -> ImportResult:
    def body(cursor: psycopg.Cursor, staging: str) -> tuple[str, int]:
        _require_no_quarantined_id(cursor, staging, ["beneficiary", "payer"])
        _require_unique(cursor, staging, "beneficiary, payer", "payments")
        negative = _scalar(
            cursor,
            f"SELECT count(*) FROM {staging} WHERE pay_amt::numeric < 0 OR pay_cnt::numeric < 0",
        )
        if negative:
            raise ImportDataError(f"payments: {negative} строк с отрицательной суммой или числом")
        cursor.execute(
            "INSERT INTO payments (beneficiary, payer, pay_amt, pay_cnt) "
            f"SELECT beneficiary, payer, pay_amt::numeric(20,2), round(pay_cnt::numeric)::integer "
            f"FROM {staging} ON CONFLICT (beneficiary, payer) DO NOTHING"
        )
        return "payments", cursor.rowcount

    return _run(connection, path, PAYMENT_COLUMNS, "stg_payments", body)


def import_person_links(connection: Connection, path: Path) -> ImportResult:
    def body(cursor: psycopg.Cursor, staging: str) -> tuple[str, int]:
        _require_no_quarantined_id(cursor, staging, ["synthetic_u"])
        _require_unique(cursor, staging, "synthetic_f, synthetic_u", "person_company_links")
        cursor.execute(
            "INSERT INTO person_company_links (synthetic_f, synthetic_u, city_name, rc_name) "
            f"SELECT synthetic_f, synthetic_u, NULLIF(city_name, ''), NULLIF(rc_name, '') "
            f"FROM {staging} ON CONFLICT (synthetic_f, synthetic_u) DO NOTHING"
        )
        return "person_company_links", cursor.rowcount

    return _run(connection, path, LINK_COLUMNS, "stg_links", body)


def import_all(connection: Connection, directory: Path, *, only: list[str] | None = None):
    """Импортировать файлы из каталога очищенных CSV; каждый файл — одной транзакцией."""
    directory = Path(directory)
    steps = {
        "companies": (import_companies, COMPANIES_FILE),
        "payments": (import_payments, PAYMENTS_FILE),
        "links": (import_person_links, LINKS_FILE),
    }
    selected = only or list(steps)
    unknown = [name for name in selected if name not in steps]
    if unknown:
        raise ValueError(f"Неизвестные наборы данных: {unknown}; доступны: {list(steps)}")
    missing = [steps[name][1] for name in selected if not (directory / steps[name][1]).is_file()]
    if missing:
        raise FileNotFoundError(f"В {directory} нет файлов: {missing}")
    results = []
    for name in selected:
        function, filename = steps[name]
        try:
            results.append(function(connection, directory / filename))
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Импорт очищенных CSV Альфа-Банка в PostgreSQL")
    parser.add_argument("--dir", required=True, type=Path, help="каталог 03_CLEANED_CSV")
    parser.add_argument("--only", action="append", choices=["companies", "payments", "links"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        with get_engine().connect() as connection:
            results = import_all(connection, args.dir, only=args.only)
    except (ImportDataError, FileNotFoundError, ValueError) as exc:
        print(f"ОШИБКА: {exc}")
        return 1
    for result in results:
        print(
            f"{result.table}: в файле={result.rows_in_file} добавлено={result.inserted} "
            f"уже_были={result.skipped_existing}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
