import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, MetaData, Numeric, String, Text
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class News(Base):
    __tablename__ = "news"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(Text, unique=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Внешний синтетический идентификатор: строка, пока нет схемы компаний.
    synthetic_company_id: Mapped[str] = mapped_column(String(255), index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(100))
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=sql_text("'{}'::jsonb")
    )


class Company(Base):
    """Обезличенная компания из очищенного ``df_Uid_data_hack``; реального названия нет."""

    __tablename__ = "companies"

    synthetic_u: Mapped[str] = mapped_column(String(32), primary_key=True)
    org_type: Mapped[str] = mapped_column(String(64))
    okfs_name: Mapped[str] = mapped_column(String(255))
    company_age_years_gradation: Mapped[str] = mapped_column(String(16))
    eco_mark_label: Mapped[str | None] = mapped_column(String(255))
    mainokved_code: Mapped[str] = mapped_column(String(16), index=True)
    mainokved_name: Mapped[str] = mapped_column(Text)
    negativemark: Mapped[bool] = mapped_column(Boolean)
    amount_workers_fns_gradation: Mapped[str] = mapped_column(String(32))
    amount_workers_spark_gradation: Mapped[str | None] = mapped_column(String(32))
    cl_type: Mapped[str] = mapped_column(String(32))
    cl_product_rko_mark: Mapped[bool] = mapped_column(Boolean)
    cl_product_gar_mark: Mapped[bool] = mapped_column(Boolean)
    cl_product_loa_mark: Mapped[bool] = mapped_column(Boolean)
    cl_product_lea_mark: Mapped[bool] = mapped_column(Boolean)
    cl_product_dep_mark: Mapped[bool] = mapped_column(Boolean)
    cl_product_zpp_mark: Mapped[bool] = mapped_column(Boolean)
    fts_flag: Mapped[bool] = mapped_column(Boolean)
    fts_country_name: Mapped[str | None] = mapped_column(String(255))
    factoring_mark: Mapped[bool] = mapped_column(Boolean)
    # Числовая годовая выручка (не категория); порог «крупный бизнес» — строго больше 15 млрд.
    revenue_company: Mapped[Decimal] = mapped_column(Numeric(20, 2), index=True)
    group_id: Mapped[str] = mapped_column(String(64), index=True)
    city: Mapped[str] = mapped_column(String(255))
    region: Mapped[str] = mapped_column(String(255), index=True)


class Payment(Base):
    """Ориентированная связь ``payer -> beneficiary`` с суммой и числом платежей.

    Внешних ключей на ``companies`` нет: многие контрагенты в основной таблице отсутствуют.
    Дат операций в данных нет.
    """

    __tablename__ = "payments"

    beneficiary: Mapped[str] = mapped_column(String(32), primary_key=True)
    payer: Mapped[str] = mapped_column(String(32), primary_key=True, index=True)
    pay_amt: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    pay_cnt: Mapped[int] = mapped_column(Integer)


class PersonCompanyLink(Base):
    """Связь анонимного физлица с компанией; роль или владение таблицей не подтверждаются."""

    __tablename__ = "person_company_links"

    synthetic_f: Mapped[str] = mapped_column(String(32), primary_key=True)
    synthetic_u: Mapped[str] = mapped_column(String(32), primary_key=True, index=True)
    city_name: Mapped[str | None] = mapped_column(String(255))
    rc_name: Mapped[str | None] = mapped_column(String(255))
