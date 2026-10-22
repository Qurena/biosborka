"""Add companies, payments and person_company_links for the cleaned Alfa CSV data."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("synthetic_u", sa.String(length=32), nullable=False),
        sa.Column("org_type", sa.String(length=64), nullable=False),
        sa.Column("okfs_name", sa.String(length=255), nullable=False),
        sa.Column("company_age_years_gradation", sa.String(length=16), nullable=False),
        sa.Column("eco_mark_label", sa.String(length=255), nullable=True),
        sa.Column("mainokved_code", sa.String(length=16), nullable=False),
        sa.Column("mainokved_name", sa.Text(), nullable=False),
        sa.Column("negativemark", sa.Boolean(), nullable=False),
        sa.Column("amount_workers_fns_gradation", sa.String(length=32), nullable=False),
        sa.Column("amount_workers_spark_gradation", sa.String(length=32), nullable=True),
        sa.Column("cl_type", sa.String(length=32), nullable=False),
        sa.Column("cl_product_rko_mark", sa.Boolean(), nullable=False),
        sa.Column("cl_product_gar_mark", sa.Boolean(), nullable=False),
        sa.Column("cl_product_loa_mark", sa.Boolean(), nullable=False),
        sa.Column("cl_product_lea_mark", sa.Boolean(), nullable=False),
        sa.Column("cl_product_dep_mark", sa.Boolean(), nullable=False),
        sa.Column("cl_product_zpp_mark", sa.Boolean(), nullable=False),
        sa.Column("fts_flag", sa.Boolean(), nullable=False),
        sa.Column("fts_country_name", sa.String(length=255), nullable=True),
        sa.Column("factoring_mark", sa.Boolean(), nullable=False),
        sa.Column("revenue_company", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("group_id", sa.String(length=64), nullable=False),
        sa.Column("city", sa.String(length=255), nullable=False),
        sa.Column("region", sa.String(length=255), nullable=False),
        sa.PrimaryKeyConstraint("synthetic_u", name=op.f("pk_companies")),
    )
    op.create_index(op.f("ix_companies_group_id"), "companies", ["group_id"], unique=False)
    op.create_index(
        op.f("ix_companies_mainokved_code"), "companies", ["mainokved_code"], unique=False
    )
    op.create_index(op.f("ix_companies_region"), "companies", ["region"], unique=False)
    op.create_index(
        op.f("ix_companies_revenue_company"), "companies", ["revenue_company"], unique=False
    )
    op.create_table(
        "payments",
        sa.Column("beneficiary", sa.String(length=32), nullable=False),
        sa.Column("payer", sa.String(length=32), nullable=False),
        sa.Column("pay_amt", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("pay_cnt", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("beneficiary", "payer", name=op.f("pk_payments")),
    )
    op.create_index(op.f("ix_payments_payer"), "payments", ["payer"], unique=False)
    op.create_table(
        "person_company_links",
        sa.Column("synthetic_f", sa.String(length=32), nullable=False),
        sa.Column("synthetic_u", sa.String(length=32), nullable=False),
        sa.Column("city_name", sa.String(length=255), nullable=True),
        sa.Column("rc_name", sa.String(length=255), nullable=True),
        sa.PrimaryKeyConstraint("synthetic_f", "synthetic_u", name=op.f("pk_person_company_links")),
    )
    op.create_index(
        op.f("ix_person_company_links_synthetic_u"),
        "person_company_links",
        ["synthetic_u"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_person_company_links_synthetic_u"), table_name="person_company_links")
    op.drop_table("person_company_links")
    op.drop_index(op.f("ix_payments_payer"), table_name="payments")
    op.drop_table("payments")
    op.drop_index(op.f("ix_companies_revenue_company"), table_name="companies")
    op.drop_index(op.f("ix_companies_region"), table_name="companies")
    op.drop_index(op.f("ix_companies_mainokved_code"), table_name="companies")
    op.drop_index(op.f("ix_companies_group_id"), table_name="companies")
    op.drop_table("companies")
