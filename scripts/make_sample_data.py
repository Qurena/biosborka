"""Генератор вымышленных демонстрационных CSV в формате очищенных файлов Альфа-Банка.

    uv run python scripts/make_sample_data.py            # перезаписывает sample_data/

Все компании, платежи и связи ВЫМЫШЛЕНЫ (идентификаторы U_9xxxx / F_9xxxx не пересекаются с
настоящими данными кейса). Файлы нужны жюри и разработчикам, чтобы проверить импорт и
демо-пользователей без закрытых данных организаторов. Данные детерминированы: повторный запуск
даёт побайтно те же файлы.
"""
# ruff: noqa: E501  (таблицы данных в одну строку на запись)

from __future__ import annotations

import csv
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "sample_data"

COMPANY_HEADER = [
    "SYNTHETIC_U", "ORG_TYPE", "OKFS_NAME", "COMPANY_AGE_YEARS_GRADATION", "ECO_MARK_LABEL",
    "MAINOKVED_CODE", "MAINOKVED_NAME", "NEGATIVEMARK", "AMOUNT_WORKERS_FNS_GRADATION",
    "AMOUNT_WORKERS_SPARK_GRADATION", "CL_TYPE", "CL_PRODUCT_RKO_MARK", "CL_PRODUCT_GAR_MARK",
    "CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK", "CL_PRODUCT_DEP_MARK", "CL_PRODUCT_ZPP_MARK",
    "FTS_FLAG", "FTS_COUNTRY_NAME", "FACTORING_MARK", "REVENUE_COMPANY", "GROUP_ID", "CITY",
    "REGION",
]  # fmt: skip

# (id, окэвэд, название, клиент, выручка, продукты РКО/ГАР/КРД/ЛИЗ/ДЕП/ЗПП, факторинг, ФТС-страна, группа, город, регион)
COMPANIES = [
    ("U_90001", "46.71", "Торговля оптовая топливом", "CLIENT", 52000000000, "110101", 0, "", "group_90001_sb", "г. Москва", "Москва"),
    ("U_90002", "46.71", "Торговля оптовая топливом", "CLIENT", 31000000000, "100100", 0, "КАЗАХСТАН", "group_90001_sb", "г. Москва", "Москва"),
    ("U_90003", "42.99", "Строительство прочих инженерных сооружений", "CLIENT", 47000000000, "111110", 1, "", "group_90003_sb", "г. Иркутск", "Иркутская область"),
    ("U_90004", "41.20", "Строительство жилых и нежилых зданий", "CLOSE_CLIENT", 38000000000, "000010", 0, "", "group_90004_sb", "г. Казань", "Татарстан (Республика)"),
    ("U_90005", "41.20", "Строительство жилых и нежилых зданий", "CLIENT", 29000000000, "101101", 0, "", "group_90005_sb", "г. Казань", "Татарстан (Республика)"),
    ("U_90006", "45.31", "Торговля оптовая автомобильными деталями", "CLIENT", 24000000000, "110011", 1, "ГЕРМАНИЯ", "group_90006_sb", "г. Санкт-Петербург", "Санкт-Петербург"),
    ("U_90007", "25.61", "Обработка металлов и нанесение покрытий", "CLIENT", 16500000000, "100110", 0, "", "group_90007_sb", "г. Екатеринбург", "Свердловская область"),
    ("U_90008", "46.90", "Торговля оптовая неспециализированная", "PROSPECT", 61000000000, "000000", 0, "", "group_90008_sb", "г. Москва", "Москва"),
    ("U_90009", "47.11", "Торговля розничная пищевыми продуктами", "CLIENT", 15000000000, "110000", 0, "", "group_90009_sb", "г. Краснодар", "Краснодарский край"),
    ("U_90010", "49.41", "Деятельность автомобильного грузового транспорта", "CLIENT", 1000, "100000", 0, "", "group_90010_sb", "г. Новосибирск", "Новосибирская область"),
    ("U_90011", "62.01", "Разработка компьютерного программного обеспечения", "CLIENT", 850000000, "110001", 0, "", "group_90011_sb", "г. Москва", "Москва"),
    ("U_90012", "10.11", "Переработка и консервирование мяса", "CLIENT", 4200000000, "101010", 1, "КИТАЙ", "group_90012_sb", "г. Белгород", "Белгородская область"),
]  # fmt: skip

# (получатель, плательщик, сумма, число операций); есть перевод себе и контрагенты вне таблицы компаний
PAYMENTS = [
    ("U_90001", "U_90002", 1250000000, 340),
    ("U_90002", "U_90001", 410000000, 120),
    ("U_90001", "U_90001", 9800000000, 52),
    ("U_90003", "U_90005", 760000000, 41),
    ("U_90005", "U_90003", 90000000, 9),
    ("U_90006", "U_90007", 33000000, 15),
    ("U_90007", "U_90009", 12000000, 6),
    ("U_90009", "U_90012", 5400000, 3),
    ("U_90011", "U_90001", 2300000, 12),
    ("U_90001", "U_97001", 1800000000, 77),  # внешний контрагент (нет в companies)
    ("U_97002", "U_90003", 640000000, 25),   # внешний контрагент
    ("U_97003", "U_90006", 2900000, 4),      # внешний контрагент
    ("U_90010", "U_90010", 15000000, 30),
    ("U_90012", "U_90004", 7600000, 8),
]  # fmt: skip

LINKS = [
    ("F_90001", "г. Москва", "МОСКОВСКИЙ", "U_90001"),
    ("F_90001", "г. Москва", "МОСКОВСКИЙ", "U_90002"),
    ("F_90002", "г. Иркутск", "СИБИРСКИЙ", "U_90003"),
    ("F_90003", "г. Казань", "ПРИВОЛЖСКИЙ", "U_90005"),
    ("F_90004", "г. Санкт-Петербург", "СЕВЕРО-ЗАПАДНЫЙ", "U_90006"),
    ("F_90005", "", "", "U_90007"),
    ("F_90006", "г. Москва", "МОСКОВСКИЙ", "U_97001"),  # компания вне таблицы
    ("F_90007", "г. Краснодар", "ЮЖНЫЙ", "U_90009"),
]  # fmt: skip


def write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter=";", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def company_row(item: tuple) -> list[str]:
    uid, okved, name, cl_type, revenue, products, factoring, fts_country, group, city, region = item
    rko, gar, loa, lea, dep, zpp = (f"{int(flag)}.0" for flag in products)
    return [
        uid, "КОММ_ОРГ", "ЧАСТНАЯ СОБСТВЕННОСТЬ", "8-15", "Оптимизация" if int(uid[-1]) % 2 else "",
        okved, name, "0.0", "Более 251" if revenue > 15_000_000_000 else "16-100", "", cl_type,
        rko, gar, loa, lea, dep, zpp, "1.0" if fts_country else "0.0", fts_country,
        f"{factoring}.0", f"{revenue}.0", group, city, region,
    ]  # fmt: skip


def main() -> None:
    OUT.mkdir(exist_ok=True)
    write(OUT / "df_Uid_data_hack_clean.csv", COMPANY_HEADER, [company_row(c) for c in COMPANIES])
    write(
        OUT / "df_Uid_payment_hack_clean.csv",
        ["BENEFICIARY", "PAYER", "PAY_AMT", "PAY_CNT"],
        [[b, p, f"{a}.0", str(n)] for b, p, a, n in PAYMENTS],
    )
    write(
        OUT / "df_Fid_Uid_link_hack_clean.csv",
        ["SYNTHETIC_F", "CITY_NAME", "RC_NAME", "SYNTHETIC_U"],
        [list(row) for row in LINKS],
    )
    print(
        f"Записано в {OUT}: {len(COMPANIES)} компаний, {len(PAYMENTS)} платежей, {len(LINKS)} связей"
    )


if __name__ == "__main__":
    main()
