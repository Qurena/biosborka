"""Remove news fields no longer included in the team's parser contract."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_news_content_kind"), "news", type_="check")
    op.drop_column("news", "raw_metadata")
    op.drop_column("news", "content_kind")
    op.drop_column("news", "fetched_at")


def downgrade() -> None:
    # Original field values cannot be recovered after they have been dropped.
    op.add_column(
        "news",
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.add_column(
        "news",
        sa.Column(
            "content_kind", sa.String(8), server_default=sa.text("'summary'"), nullable=False
        ),
    )
    op.alter_column("news", "content_kind", server_default=None)
    op.add_column(
        "news",
        sa.Column(
            "raw_metadata",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_news_content_kind"), "news", "content_kind IN ('summary', 'fulltext')"
    )
