"""Add demo sessions, persistent issues/jobs/chats and per-user news state."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE digest_sessions (
      token_hash varchar(64) CONSTRAINT pk_digest_sessions PRIMARY KEY,
      user_id uuid NOT NULL REFERENCES users(id), created_at timestamptz NOT NULL,
      expires_at timestamptz NOT NULL);
    CREATE INDEX ix_digest_sessions_user_id ON digest_sessions(user_id);
    CREATE INDEX ix_digest_sessions_expires_at ON digest_sessions(expires_at);
    CREATE TABLE digest_issues (
      id uuid CONSTRAINT pk_digest_issues PRIMARY KEY,
      company_id varchar(32) NOT NULL REFERENCES companies(synthetic_u),
      issue_date date NOT NULL, recipient_role varchar(8) NOT NULL,
      cutoff timestamptz NOT NULL, created_at timestamptz NOT NULL,
      delivery_json jsonb, private_snapshot jsonb,
      CONSTRAINT uq_digest_issue_day UNIQUE(company_id,issue_date,recipient_role),
      CONSTRAINT ck_digest_issues_digest_issue_role
        CHECK (recipient_role IN ('CEO','CFO','OWNER')));
    CREATE TABLE digest_chats (
      id uuid CONSTRAINT pk_digest_chats PRIMARY KEY,
      issue_id uuid NOT NULL REFERENCES digest_issues(id),
      owner_user_id uuid NOT NULL REFERENCES users(id), created_at timestamptz NOT NULL,
      expires_at timestamptz NOT NULL,
      CONSTRAINT uq_digest_chat_owner UNIQUE(issue_id,owner_user_id));
    CREATE INDEX ix_digest_chats_expires_at ON digest_chats(expires_at);
    CREATE TABLE digest_jobs (
      id uuid CONSTRAINT pk_digest_jobs PRIMARY KEY, kind varchar(16) NOT NULL,
      status varchar(16) NOT NULL, issue_id uuid NOT NULL REFERENCES digest_issues(id),
      owner_user_id uuid NOT NULL REFERENCES users(id), chat_id uuid REFERENCES digest_chats(id),
      question_message_id uuid, created_at timestamptz NOT NULL,
      started_at timestamptz, finished_at timestamptz, lease_token uuid, lease_until timestamptz,
      attempt integer DEFAULT 0 NOT NULL, error_json jsonb,
      CONSTRAINT ck_digest_jobs_digest_job_kind CHECK (kind IN ('issue','followup')),
      CONSTRAINT ck_digest_jobs_digest_job_status
        CHECK (status IN ('queued','running','succeeded','failed')));
    CREATE INDEX ix_digest_jobs_status ON digest_jobs(status);
    CREATE UNIQUE INDEX uq_digest_issue_job ON digest_jobs(issue_id) WHERE kind='issue';
    CREATE UNIQUE INDEX uq_digest_active_followup ON digest_jobs(chat_id)
      WHERE kind='followup' AND status IN ('queued','running');
    CREATE TABLE digest_messages (
      id uuid CONSTRAINT pk_digest_messages PRIMARY KEY,
      chat_id uuid NOT NULL REFERENCES digest_chats(id), job_id uuid REFERENCES digest_jobs(id),
      sequence integer NOT NULL,
      role varchar(16) NOT NULL, kind varchar(16) NOT NULL, news_id uuid, intent varchar(16),
      text text, followup_json jsonb, created_at timestamptz NOT NULL,
      CONSTRAINT ck_digest_messages_digest_message_role CHECK (role IN ('user','assistant')),
      CONSTRAINT ck_digest_messages_digest_message_kind
        CHECK (kind IN ('issue','card','question','followup')),
      CONSTRAINT uq_digest_message_sequence UNIQUE(chat_id,sequence));
    CREATE INDEX ix_digest_messages_chat_id ON digest_messages(chat_id);
    CREATE UNIQUE INDEX uq_digest_card ON digest_messages(chat_id,news_id) WHERE kind='card';
    CREATE UNIQUE INDEX uq_digest_issue_message ON digest_messages(chat_id) WHERE kind='issue';
    CREATE UNIQUE INDEX uq_digest_followup_message ON digest_messages(job_id) WHERE kind='followup';
    CREATE TABLE digest_news_states (
      user_id uuid REFERENCES users(id), company_id varchar(32) REFERENCES companies(synthetic_u),
      news_id uuid REFERENCES news(id), pinned boolean DEFAULT false NOT NULL,
      hidden boolean DEFAULT false NOT NULL, feedback varchar(64), updated_at timestamptz NOT NULL,
      CONSTRAINT pk_digest_news_states PRIMARY KEY(user_id,company_id,news_id));
    CREATE TABLE digest_idempotency (
      user_id uuid REFERENCES users(id), operation varchar(160), key varchar(128),
      request_hash varchar(64) NOT NULL, resource_id uuid, created_at timestamptz NOT NULL,
      CONSTRAINT pk_digest_idempotency PRIMARY KEY(user_id,operation,key));
    """)


def downgrade():
    for table in (
        "digest_idempotency",
        "digest_news_states",
        "digest_messages",
        "digest_jobs",
        "digest_chats",
        "digest_issues",
        "digest_sessions",
    ):
        op.drop_table(table)
