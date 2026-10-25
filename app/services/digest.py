"""Short transactional operations for the demo integration. No ML imports or calls."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.digest_models import (
    DemoSession,
    DigestChat,
    DigestIdempotency,
    DigestIssue,
    DigestJob,
    DigestMessage,
    DigestNewsState,
)
from app.db.models import Company, News, User
from app.services.digest_config import get_digest_settings

MOSCOW = ZoneInfo("Europe/Moscow")
ROLE_MAP = {"генеральный директор": "CEO", "финансовый директор": "CFO", "собственник": "OWNER"}


def utcnow():
    return datetime.now(UTC)


class DigestError(Exception):
    def __init__(self, code: str, status: int = 409):
        super().__init__(code)
        self.code, self.status = code, status


@dataclass(frozen=True)
class Actor:
    user_id: UUID
    company_id: str
    role: str
    display_name: str
    industry: str
    position: str


def actor_for_user(db: Session, user_id: UUID) -> Actor:
    user = db.get(User, user_id)
    if not user or user.context.get("demo") is not True or user.role not in ROLE_MAP:
        raise DigestError("INVALID_DEMO_PROFILE", 403)
    company = db.get(Company, user.synthetic_company_id)
    if not company or company.cl_type != "CLIENT" or company.synthetic_u == "U_428697":
        raise DigestError("INVALID_DEMO_PROFILE", 403)
    return Actor(
        user.id,
        company.synthetic_u,
        ROLE_MAP[user.role],
        user.display_name,
        company.mainokved_name,
        user.role,
    )


def profiles(db: Session):
    if not get_digest_settings().demo_enabled:
        raise DigestError("DEMO_DISABLED", 404)
    rows = db.scalars(select(User).where(User.context["demo"].astext == "true").order_by(User.id))
    result = []
    for user in rows:
        try:
            actor = actor_for_user(db, user.id)
        except DigestError:
            continue
        result.append(
            {
                "user_id": str(actor.user_id),
                "display_name": actor.display_name,
                "company_id": actor.company_id,
                "company_label": f"Компания {actor.company_id}",
                "recipient_role": actor.role,
            }
        )
    return {"profiles": result}


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user_id):
    if not get_digest_settings().demo_enabled:
        raise DigestError("DEMO_DISABLED", 404)
    actor_for_user(db, user_id)
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(
        DemoSession(
            token_hash=token_hash(token),
            user_id=user_id,
            created_at=now,
            expires_at=now + timedelta(hours=get_digest_settings().session_hours),
        )
    )
    return token


def actor_for_token(db: Session, token):
    if not token or len(token) > 128:
        raise DigestError("UNAUTHENTICATED", 401)
    session = db.get(DemoSession, token_hash(token))
    if not session or session.expires_at <= utcnow():
        raise DigestError("UNAUTHENTICATED", 401)
    try:
        return actor_for_user(db, session.user_id)
    except DigestError:
        raise DigestError("UNAUTHENTICATED", 401) from None


def me(actor):
    now = utcnow()
    initials = "".join(part[0] for part in actor.display_name.split()[:2]).upper()
    return {
        "user": {
            "user_id": str(actor.user_id),
            "full_name": actor.display_name,
            "initials": initials,
            "position": actor.position,
        },
        "today": now.astimezone(MOSCOW).date().isoformat(),
        "server_time": now,
        "companies": [
            {
                "company_id": actor.company_id,
                "name": f"Компания {actor.company_id}",
                "short_name": f"Компания {actor.company_id}",
                "initials": "К",
                "industry": actor.industry,
                "recipient_role": actor.role,
            }
        ],
    }


def check_company(actor, company_id):
    if actor.company_id != company_id:
        raise DigestError("NOT_FOUND", 404)


def get_issue(db, actor, issue_id, *, lock=False):
    stmt = select(DigestIssue).where(
        DigestIssue.id == issue_id,
        DigestIssue.company_id == actor.company_id,
        DigestIssue.recipient_role == actor.role,
    )
    if lock:
        stmt = stmt.with_for_update()
    issue = db.scalar(stmt)
    if not issue:
        raise DigestError("NOT_FOUND", 404)
    return issue


def issue_job(db, issue):
    return db.scalars(
        select(DigestJob).where(DigestJob.issue_id == issue.id, DigestJob.kind == "issue")
    ).one()


def job_ref(job):
    return {"job_id": str(job.id), "status": job.status, "error": job.error_json}


def chat_meta(chat, now=None):
    now = now or utcnow()
    return {
        "chat_id": str(chat.id),
        "created_at": chat.created_at,
        "expires_at": chat.expires_at,
        "can_post": now < chat.expires_at,
    }


def ensure_chat(db, issue, actor):
    chat = db.scalar(
        select(DigestChat).where(
            DigestChat.issue_id == issue.id, DigestChat.owner_user_id == actor.user_id
        )
    )
    if chat:
        return chat
    # Serialize new dependent chats with snapshot cleanup. Refresh a possibly stale ORM row.
    issue = db.scalars(
        select(DigestIssue)
        .where(DigestIssue.id == issue.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if (
        not issue.delivery_json
        or issue.delivery_json["status"] != "ready"
        or issue.private_snapshot is None
    ):
        return None
    now = utcnow()
    identifier = uuid4()
    db.execute(
        insert(DigestChat)
        .values(
            id=identifier,
            issue_id=issue.id,
            owner_user_id=actor.user_id,
            created_at=now,
            expires_at=now + timedelta(hours=72),
        )
        .on_conflict_do_nothing(index_elements=["issue_id", "owner_user_id"])
    )
    chat = db.scalars(
        select(DigestChat).where(
            DigestChat.issue_id == issue.id, DigestChat.owner_user_id == actor.user_id
        )
    ).one()
    first = next(
        (item for item in issue.delivery_json["items"] if item["analysis"] is not None), None
    )
    db.execute(
        insert(DigestMessage)
        .values(
            id=uuid4(),
            chat_id=chat.id,
            sequence=1,
            role="assistant",
            kind="issue",
            news_id=UUID(first["news_id"]) if first else None,
            created_at=now,
        )
        .on_conflict_do_nothing()
    )
    return chat


def issue_meta(db, actor, issue):
    job = issue_job(db, issue)
    chat = ensure_chat(db, issue, actor) if job.status == "succeeded" else None
    delivery = issue.delivery_json if job.status == "succeeded" else None
    return {
        "issue_id": str(issue.id),
        "company_id": issue.company_id,
        "issue_date": issue.issue_date.isoformat(),
        "recipient_role": issue.recipient_role,
        "job": job_ref(job),
        "delivery_status": delivery["status"] if delivery else None,
        "items_count": len(delivery["items"]) if delivery else None,
        "chat": chat_meta(chat) if chat else None,
    }


def state_value(state):
    return {
        "pinned": state.pinned,
        "hidden": state.hidden,
        "feedback": state.feedback,
        "updated_at": state.updated_at,
    }


def issue_response(db, actor, issue):
    meta = issue_meta(db, actor, issue)
    delivery = issue.delivery_json if meta["job"]["status"] == "succeeded" else None
    ids = [UUID(item["news_id"]) for item in delivery["items"]] if delivery else []
    states = (
        db.scalars(
            select(DigestNewsState).where(
                DigestNewsState.user_id == actor.user_id,
                DigestNewsState.company_id == actor.company_id,
                DigestNewsState.news_id.in_(ids),
            )
        ).all()
        if ids
        else []
    )
    return {
        "issue": meta,
        "delivery": delivery,
        "news_meta": {},
        "user_state": {str(row.news_id): state_value(row) for row in states},
    }


def idempotency(db, actor, operation, key, body):
    if not key or not 1 <= len(key) <= 128:
        raise DigestError("IDEMPOTENCY_KEY_REQUIRED", 422)
    digest = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    db.execute(
        insert(DigestIdempotency)
        .values(
            user_id=actor.user_id,
            operation=operation,
            key=key,
            request_hash=digest,
            created_at=utcnow(),
        )
        .on_conflict_do_nothing(index_elements=["user_id", "operation", "key"])
    )
    row = db.scalars(
        select(DigestIdempotency)
        .where(
            DigestIdempotency.user_id == actor.user_id,
            DigestIdempotency.operation == operation,
            DigestIdempotency.key == key,
        )
        .with_for_update()
    ).one()
    if row.request_hash != digest:
        raise DigestError("IDEMPOTENCY_CONFLICT")
    return row


def prepare_issue(db, actor, company_id, key):
    check_company(actor, company_id)
    idem = idempotency(db, actor, f"prepare:{company_id}", key, {})
    if idem.resource_id:
        return get_issue(db, actor, idem.resource_id)
    now = utcnow()
    identifier = uuid4()
    created = db.scalar(
        insert(DigestIssue)
        .values(
            id=identifier,
            company_id=company_id,
            issue_date=now.astimezone(MOSCOW).date(),
            recipient_role=actor.role,
            cutoff=now,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["company_id", "issue_date", "recipient_role"])
        .returning(DigestIssue.id)
    )
    issue = db.scalars(
        select(DigestIssue)
        .where(
            DigestIssue.company_id == company_id,
            DigestIssue.issue_date == now.astimezone(MOSCOW).date(),
            DigestIssue.recipient_role == actor.role,
        )
        .with_for_update()
    ).one()
    if created:
        db.add(
            DigestJob(
                kind="issue",
                status="queued",
                issue_id=issue.id,
                owner_user_id=actor.user_id,
                created_at=now,
                attempt=0,
            )
        )
        db.flush()
    idem.resource_id = issue.id
    return issue


def list_issues(db, actor, company_id):
    check_company(actor, company_id)
    now = utcnow()
    cutoff = now - timedelta(hours=72)
    live_owned_chat = exists(
        select(DigestChat.id).where(
            DigestChat.issue_id == DigestIssue.id,
            DigestChat.owner_user_id == actor.user_id,
            DigestChat.expires_at > now,
        )
    )
    rows = db.scalars(
        select(DigestIssue)
        .where(
            DigestIssue.company_id == company_id,
            DigestIssue.recipient_role == actor.role,
            (DigestIssue.cutoff >= cutoff) | live_owned_chat,
        )
        .order_by(DigestIssue.issue_date.desc())
    ).all()
    return {
        "company_id": company_id,
        "window_hours": 72,
        "issues": [issue_meta(db, actor, issue) for issue in rows],
    }


def reset_job(job):
    if job.status != "failed" or not job.error_json or not job.error_json.get("retryable"):
        raise DigestError("RETRY_NOT_ALLOWED")
    job.status, job.error_json = "queued", None
    job.lease_token = job.lease_until = job.finished_at = job.started_at = None


def retry_issue(db, actor, identifier, key):
    idem = idempotency(db, actor, f"retry-issue:{identifier}", key, {})
    issue = get_issue(db, actor, identifier, lock=True)
    if not idem.resource_id:
        job = db.scalars(
            select(DigestJob)
            .where(DigestJob.issue_id == issue.id, DigestJob.kind == "issue")
            .with_for_update()
        ).one()
        reset_job(job)
        idem.resource_id = issue.id
    return issue


def get_chat(db, actor, identifier, *, lock=False):
    stmt = select(DigestChat).where(
        DigestChat.id == identifier, DigestChat.owner_user_id == actor.user_id
    )
    chat = db.scalar(stmt.with_for_update() if lock else stmt)
    if not chat:
        raise DigestError("NOT_FOUND", 404)
    issue = get_issue(db, actor, chat.issue_id)
    if chat.expires_at <= utcnow():
        raise DigestError("CHAT_EXPIRED", 410)
    return chat, issue


def next_sequence(db, chat_id):
    # Caller holds the chat row lock; timestamps alone cannot order equal-time messages.
    return (
        db.scalar(select(func.max(DigestMessage.sequence)).where(DigestMessage.chat_id == chat_id))
        or 0
    ) + 1


def message_value(message):
    result = {
        "message_id": str(message.id),
        "job_id": str(message.job_id) if message.job_id else None,
        "role": message.role,
        "kind": message.kind,
        "news_id": str(message.news_id) if message.news_id else None,
        "intent": message.intent,
        "text": message.text,
        "created_at": message.created_at,
    }
    if message.followup_json is not None:
        result["followup"] = message.followup_json
    return result


def chat_response(db, actor, identifier):
    chat, issue = get_chat(db, actor, identifier)
    messages = db.scalars(
        select(DigestMessage)
        .where(DigestMessage.chat_id == chat.id)
        .order_by(DigestMessage.sequence)
    ).all()
    jobs = db.scalars(
        select(DigestJob)
        .where(DigestJob.chat_id == chat.id, DigestJob.kind == "followup")
        .order_by(DigestJob.created_at)
    ).all()
    return {
        "chat": {**chat_meta(chat), "issue_id": str(issue.id)},
        "messages": [message_value(m) for m in messages],
        "jobs": [job_ref(j) for j in jobs],
    }


def post_message(db, actor, identifier, body, key):
    chat, issue = get_chat(db, actor, identifier, lock=True)
    if issue.delivery_json is None or issue.private_snapshot is None:
        raise DigestError("CONTEXT_EXPIRED", 410)
    item = next(
        (row for row in issue.delivery_json["items"] if row["news_id"] == body.get("news_id")), None
    )
    if body.get("news_id") and item is None:
        raise DigestError("INVALID_NEWS", 422)
    if body["kind"] == "card":
        if item is None or item["analysis"] is None:
            raise DigestError("NO_ANALYSIS")
        message = db.scalar(
            select(DigestMessage).where(
                DigestMessage.chat_id == chat.id,
                DigestMessage.kind.in_(["issue", "card"]),
                DigestMessage.news_id == UUID(body["news_id"]),
            )
        )
        if not message:
            message = DigestMessage(
                chat_id=chat.id,
                sequence=next_sequence(db, chat.id),
                role="assistant",
                kind="card",
                news_id=UUID(body["news_id"]),
                created_at=utcnow(),
            )
            db.add(message)
            db.flush()
        return {"messages": [message_value(message)], "job": None}
    if not body["text"].strip():
        raise DigestError("INVALID_INPUT", 422)
    idem = idempotency(db, actor, f"question:{chat.id}", key, body)
    if idem.resource_id:
        job = db.get(DigestJob, idem.resource_id)
        return {
            "messages": [message_value(db.get(DigestMessage, job.question_message_id))],
            "job": job_ref(job),
        }
    active = db.scalar(
        select(DigestJob.id).where(
            DigestJob.chat_id == chat.id,
            DigestJob.kind == "followup",
            DigestJob.status.in_(["queued", "running"]),
        )
    )
    if active:
        raise DigestError("FOLLOWUP_IN_PROGRESS")
    now = utcnow()
    message_id, job_id = uuid4(), uuid4()
    job = DigestJob(
        id=job_id,
        kind="followup",
        status="queued",
        issue_id=issue.id,
        owner_user_id=actor.user_id,
        chat_id=chat.id,
        question_message_id=message_id,
        created_at=now,
        attempt=0,
    )
    db.add(job)
    db.flush()
    message = DigestMessage(
        id=message_id,
        chat_id=chat.id,
        sequence=next_sequence(db, chat.id),
        job_id=job_id,
        role="user",
        kind="question",
        news_id=UUID(body["news_id"]) if body.get("news_id") else None,
        intent=body.get("intent"),
        text=body["text"],
        created_at=now,
    )
    db.add(message)
    db.flush()
    idem.resource_id = job.id
    return {"messages": [message_value(message)], "job": job_ref(job)}


def get_job(db, actor, identifier, *, lock=False):
    stmt = select(DigestJob).where(
        DigestJob.id == identifier, DigestJob.owner_user_id == actor.user_id
    )
    job = db.scalar(stmt.with_for_update() if lock else stmt)
    if not job:
        raise DigestError("NOT_FOUND", 404)
    get_issue(db, actor, job.issue_id)
    if job.chat_id:
        get_chat(db, actor, job.chat_id)
    return job


def job_response(db, actor, identifier):
    job = get_job(db, actor, identifier)
    messages = (
        db.scalars(
            select(DigestMessage).where(
                DigestMessage.job_id == job.id, DigestMessage.kind == "followup"
            )
        ).all()
        if job.status == "succeeded"
        else []
    )
    return {**job_ref(job), "messages": [message_value(m) for m in messages]}


def retry_followup(db, actor, identifier, key):
    initial = get_job(db, actor, identifier)
    if initial.kind != "followup":
        raise DigestError("USE_ISSUE_RETRY")
    get_chat(db, actor, initial.chat_id, lock=True)
    idem = idempotency(db, actor, f"retry-followup:{identifier}", key, {})
    job = get_job(db, actor, identifier, lock=True)
    if not idem.resource_id:
        if db.scalar(
            select(DigestJob.id).where(
                DigestJob.chat_id == job.chat_id,
                DigestJob.id != job.id,
                DigestJob.status.in_(["queued", "running"]),
            )
        ):
            raise DigestError("FOLLOWUP_IN_PROGRESS")
        reset_job(job)
        idem.resource_id = job.id
    return job_ref(job)


def patch_state(db, actor, company_id, news_id, values):
    check_company(actor, company_id)
    if db.get(News, news_id) is None:
        raise DigestError("NOT_FOUND", 404)
    db.execute(
        insert(DigestNewsState)
        .values(user_id=actor.user_id, company_id=company_id, news_id=news_id, updated_at=utcnow())
        .on_conflict_do_nothing(index_elements=["user_id", "company_id", "news_id"])
    )
    state = db.scalars(
        select(DigestNewsState)
        .where(
            DigestNewsState.user_id == actor.user_id,
            DigestNewsState.company_id == company_id,
            DigestNewsState.news_id == news_id,
        )
        .with_for_update()
    ).one()
    for name, value in values.items():
        setattr(state, name, value)
    state.updated_at = utcnow()
    db.flush()
    return state_value(state)
