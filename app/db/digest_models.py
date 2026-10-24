"""Additive integration storage; existing domain models are unchanged."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class DemoSession(Base):
    __tablename__ = "digest_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DigestIssue(Base):
    __tablename__ = "digest_issues"
    __table_args__ = (
        UniqueConstraint("company_id", "issue_date", "recipient_role", name="uq_digest_issue_day"),
        CheckConstraint("recipient_role IN ('CEO','CFO','OWNER')", name="digest_issue_role"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.synthetic_u"))
    issue_date: Mapped[date] = mapped_column(Date)
    recipient_role: Mapped[str] = mapped_column(String(8))
    cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    delivery_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    private_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class DigestChat(Base):
    __tablename__ = "digest_chats"
    __table_args__ = (UniqueConstraint("issue_id", "owner_user_id", name="uq_digest_chat_owner"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    issue_id: Mapped[UUID] = mapped_column(ForeignKey("digest_issues.id"))
    owner_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DigestJob(Base):
    __tablename__ = "digest_jobs"
    __table_args__ = (
        CheckConstraint("kind IN ('issue','followup')", name="digest_job_kind"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed')", name="digest_job_status"
        ),
        Index(
            "uq_digest_issue_job", "issue_id", unique=True, postgresql_where=text("kind='issue'")
        ),
        Index(
            "uq_digest_active_followup",
            "chat_id",
            unique=True,
            postgresql_where=text("kind='followup' AND status IN ('queued','running')"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    issue_id: Mapped[UUID] = mapped_column(ForeignKey("digest_issues.id"))
    owner_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    chat_id: Mapped[UUID | None] = mapped_column(ForeignKey("digest_chats.id"))
    question_message_id: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None] = mapped_column()
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class DigestMessage(Base):
    __tablename__ = "digest_messages"
    __table_args__ = (
        UniqueConstraint("chat_id", "sequence", name="uq_digest_message_sequence"),
        CheckConstraint("role IN ('user','assistant')", name="digest_message_role"),
        CheckConstraint(
            "kind IN ('issue','card','question','followup')", name="digest_message_kind"
        ),
        Index(
            "uq_digest_card",
            "chat_id",
            "news_id",
            unique=True,
            postgresql_where=text("kind='card'"),
        ),
        Index(
            "uq_digest_issue_message", "chat_id", unique=True, postgresql_where=text("kind='issue'")
        ),
        Index(
            "uq_digest_followup_message",
            "job_id",
            unique=True,
            postgresql_where=text("kind='followup'"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    sequence: Mapped[int] = mapped_column(Integer)
    chat_id: Mapped[UUID] = mapped_column(ForeignKey("digest_chats.id"), index=True)
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("digest_jobs.id"))
    role: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))
    news_id: Mapped[UUID | None] = mapped_column()
    intent: Mapped[str | None] = mapped_column(String(16))
    text: Mapped[str | None] = mapped_column(Text)
    followup_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DigestNewsState(Base):
    __tablename__ = "digest_news_states"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.synthetic_u"), primary_key=True)
    news_id: Mapped[UUID] = mapped_column(ForeignKey("news.id"), primary_key=True)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    feedback: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DigestIdempotency(Base):
    __tablename__ = "digest_idempotency"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    operation: Mapped[str] = mapped_column(String(160), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    resource_id: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
