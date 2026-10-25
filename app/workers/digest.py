"""Persistent PostgreSQL worker. No in-process queue and no ML in HTTP handlers."""

import argparse
import logging
import threading
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, exists, select, update
from sqlalchemy.orm import Session

from app.db.digest_models import DemoSession, DigestChat, DigestIssue, DigestJob, DigestMessage
from app.db.session import get_engine
from app.services import digest as service
from app.services.digest_config import get_digest_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claim:
    identifier: UUID
    token: UUID
    kind: str


class LeaseLost(Exception):
    pass


def claim_next(engine, *, kind=None):
    if kind not in {None, "issue", "followup"}:
        raise ValueError("Unknown digest job kind")
    now = service.utcnow()
    with Session(engine) as db, db.begin():
        expired = db.scalars(
            select(DigestJob)
            .where(DigestJob.status == "running", DigestJob.lease_until <= now)
            .with_for_update(skip_locked=True)
        ).all()
        for job in expired:
            job.status, job.finished_at = "failed", now
            job.error_json = {
                "code": "WORKER_OUTCOME_UNKNOWN",
                "stage": "worker",
                "retryable": False,
            }
            job.lease_token = job.lease_until = None
        queued = select(DigestJob).where(DigestJob.status == "queued")
        if kind is not None:
            queued = queued.where(DigestJob.kind == kind)
        job = db.scalar(
            queued.order_by(DigestJob.created_at, DigestJob.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if job is None:
            return None
        token = uuid4()
        job.status, job.started_at, job.error_json = "running", now, None
        job.attempt += 1
        job.lease_token, job.lease_until = (
            token,
            now + timedelta(seconds=get_digest_settings().lease_seconds),
        )
        return Claim(job.id, token, job.kind)


def owns_lease(job, claim):
    return bool(
        job
        and job.status == "running"
        and job.lease_token == claim.token
        and job.lease_until
        and job.lease_until > service.utcnow()
    )


def renew_lease(engine, claim):
    now = service.utcnow()
    with Session(engine) as db, db.begin():
        result = db.execute(
            update(DigestJob)
            .where(
                DigestJob.id == claim.identifier,
                DigestJob.status == "running",
                DigestJob.lease_token == claim.token,
                DigestJob.lease_until > now,
            )
            .values(lease_until=now + timedelta(seconds=get_digest_settings().lease_seconds))
        )
        return result.rowcount == 1


def heartbeat(engine, claim, stop):
    interval = max(1, get_digest_settings().lease_seconds / 3)
    while not stop.wait(interval):
        try:
            if not renew_lease(engine, claim):
                return
        except Exception:
            logger.error("Lease heartbeat failed for job %s", claim.identifier)
            return


def accepted_question(db, job):
    question = db.get(DigestMessage, job.question_message_id)
    if (
        question is None
        or question.kind != "question"
        or question.chat_id != job.chat_id
        or question.job_id != job.id
    ):
        raise service.DigestError("INVALID_QUESTION", 409)
    return question


def load_inputs(engine, claim):
    with Session(engine) as db, db.begin():
        job = db.get(DigestJob, claim.identifier)
        if not owns_lease(job, claim):
            raise LeaseLost()
        actor = service.actor_for_user(db, job.owner_user_id)
        issue = service.get_issue(db, actor, job.issue_id)
        result = {
            "company_id": issue.company_id,
            "role": issue.recipient_role,
            "cutoff": issue.cutoff,
        }
        if claim.kind == "followup":
            # Follow-ups may start and finish on any day while this chat's TTL is live.
            service.get_chat(db, actor, job.chat_id)
            if issue.private_snapshot is None:
                raise service.DigestError("CONTEXT_EXPIRED", 410)
            question = accepted_question(db, job)
            history_rows = db.scalars(
                select(DigestMessage)
                .join(DigestJob, DigestMessage.job_id == DigestJob.id)
                .where(
                    DigestMessage.chat_id == job.chat_id,
                    DigestJob.status == "succeeded",
                    DigestJob.id != job.id,
                    DigestMessage.kind.in_(["question", "followup"]),
                )
                .order_by(DigestMessage.sequence)
            ).all()
            history = [
                {
                    "role": row.role,
                    "content": row.text if row.kind == "question" else row.followup_json["answer"],
                    **({"news_id": str(row.news_id)} if row.news_id else {}),
                    **({"intent": row.intent} if row.intent else {}),
                }
                for row in history_rows
            ]
            result.update(
                snapshot=issue.private_snapshot,
                question=question.text,
                history=history,
                news_id=question.news_id,
                intent=question.intent,
            )
        return result


def run_issue(engine, company_id, role, cutoff):
    # Lazy imports: the ordinary API image does not contain ML runtime dependencies.
    from app.ml.bridge import MLJobError, run_for_company
    from app.ml.settings import LLMSettings, PipelineSettings

    options = PipelineSettings()
    key = LLMSettings().api_key if options.generate else None
    if options.generate and not (key and key.get_secret_value().strip()):
        raise MLJobError("LLM_NOT_CONFIGURED", "generation", True)
    return run_for_company(engine, company_id, role, options, until=cutoff)


def run_followup(snapshot, question, history, *, news_id=None, intent=None):
    from app.ml.followup import answer_followup

    return answer_followup(snapshot, question, history, news_id=news_id, intent=intent)


def safe_error(error, stage):
    import httpx

    from app.ml.bridge import MLJobError
    from app.ml.errors import LLMNotConfiguredError
    from app.ml.generation import ModelOutputError

    if isinstance(error, LLMNotConfiguredError):
        return {"code": "LLM_NOT_CONFIGURED", "stage": "generation", "retryable": True}
    if isinstance(error, ModelOutputError):
        return {"code": "MODEL_OUTPUT_INVALID", "stage": "generation", "retryable": False}
    if isinstance(error, MLJobError):
        return error.as_dict()
    if isinstance(error, service.DigestError):
        return {"code": error.code, "stage": stage, "retryable": False}
    if isinstance(error, httpx.HTTPError):
        return {"code": "LLM_UNAVAILABLE", "stage": "generation", "retryable": True}
    return {"code": "ML_STAGE_FAILED", "stage": stage, "retryable": False}


def fail_claim(engine, claim, error):
    with Session(engine) as db, db.begin():
        job = db.scalar(select(DigestJob).where(DigestJob.id == claim.identifier).with_for_update())
        if not owns_lease(job, claim):
            return False
        job.status, job.error_json, job.finished_at = "failed", error, service.utcnow()
        job.lease_token = job.lease_until = None
        return True


def publish(engine, claim, result):
    from app.ml.delivery import DigestResponse, FollowupResponse

    with Session(engine) as db, db.begin():
        initial = db.get(DigestJob, claim.identifier)
        if not owns_lease(initial, claim):
            raise LeaseLost()
        actor = service.actor_for_user(db, initial.owner_user_id)
        # Consistent lock order with HTTP: issue for issue jobs, chat for follow-ups.
        if claim.kind == "followup":
            chat, issue = service.get_chat(db, actor, initial.chat_id, lock=True)
        else:
            issue = service.get_issue(db, actor, initial.issue_id, lock=True)
        job = db.scalar(
            select(DigestJob)
            .where(DigestJob.id == claim.identifier)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not owns_lease(job, claim):
            raise LeaseLost()
        if claim.kind == "issue":
            response = DigestResponse.model_validate(result.response.model_dump(mode="json"))
            profile = result.private_snapshot["profile"]
            if (
                response.company_id != issue.company_id
                or response.recipient_role != issue.recipient_role
                or profile["selected_company_id"] != issue.company_id
                or profile["recipient_role"] != issue.recipient_role
            ):
                raise ValueError("Worker result belongs to another scope")
            issue.delivery_json = response.model_dump(mode="json")
            issue.private_snapshot = result.private_snapshot
            job.status = "succeeded"
            db.flush()
            chat = service.ensure_chat(db, issue, actor)
            job.chat_id = chat.id if chat else None
        else:
            # Recheck the chat's exact expiry after waiting for the lock.
            service.get_chat(db, actor, job.chat_id)
            response = FollowupResponse.model_validate(result.model_dump(mode="json"))
            if (
                response.company_id != issue.company_id
                or response.recipient_role != issue.recipient_role
            ):
                raise ValueError("Worker reply belongs to another scope")
            question = accepted_question(db, job)
            db.add(
                DigestMessage(
                    chat_id=chat.id,
                    sequence=service.next_sequence(db, chat.id),
                    job_id=job.id,
                    role="assistant",
                    kind="followup",
                    news_id=question.news_id,
                    intent=question.intent,
                    followup_json=response.model_dump(mode="json"),
                    created_at=service.utcnow(),
                )
            )
            job.status = "succeeded"
        job.finished_at, job.error_json = service.utcnow(), None
        job.lease_token = job.lease_until = None


def process_one(engine, *, issue_runner=None, followup_runner=None, with_heartbeat=True, kind=None):
    claim = claim_next(engine, kind=kind)
    if claim is None:
        return False
    stop = threading.Event()
    thread = threading.Thread(target=heartbeat, args=(engine, claim, stop), daemon=True)
    if with_heartbeat:
        thread.start()
    stage = "snapshot"
    try:
        data = load_inputs(engine, claim)
        stage = "generation"
        if claim.kind == "issue":
            result = (issue_runner or run_issue)(
                engine, data["company_id"], data["role"], data["cutoff"]
            )
        else:
            result = (followup_runner or run_followup)(
                data["snapshot"],
                data["question"],
                data["history"],
                news_id=data["news_id"],
                intent=data["intent"],
            )
        stage = "publication"
        publish(engine, claim, result)
    except LeaseLost:
        logger.warning("Stale worker result discarded for job %s", claim.identifier)
    except Exception as error:
        fail_claim(engine, claim, safe_error(error, stage))
        logger.error("Job %s failed: %s", claim.identifier, type(error).__name__)
    finally:
        stop.set()
        if with_heartbeat:
            thread.join(timeout=2)
    return True


def cleanup_expired(engine):
    """Remove content but retain ownership/unique expiry tombstones. Never touch news."""
    now = service.utcnow()
    with Session(engine) as db, db.begin():
        expired_ids = select(DigestChat.id).where(DigestChat.expires_at <= now)
        db.execute(
            update(DigestJob)
            .where(DigestJob.chat_id.in_(expired_ids), DigestJob.status.in_(["queued", "running"]))
            .values(
                status="failed",
                finished_at=now,
                lease_token=None,
                lease_until=None,
                error_json={"code": "CHAT_EXPIRED", "stage": "publication", "retryable": False},
            )
        )
        db.execute(delete(DigestMessage).where(DigestMessage.chat_id.in_(expired_ids)))
        any_chat = exists(select(DigestChat.id).where(DigestChat.issue_id == DigestIssue.id))
        live_chat = exists(
            select(DigestChat.id).where(
                DigestChat.issue_id == DigestIssue.id, DigestChat.expires_at > now
            )
        )
        active_job = exists(
            select(DigestJob.id).where(
                DigestJob.issue_id == DigestIssue.id, DigestJob.status.in_(["queued", "running"])
            )
        )
        db.execute(
            update(DigestIssue)
            .where(
                (any_chat & ~live_chat)
                | (~any_chat & (DigestIssue.created_at <= now - timedelta(hours=72))),
                ~active_job,
            )
            .values(private_snapshot=None)
        )
        db.execute(delete(DemoSession).where(DemoSession.expires_at <= now))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--cleanup-only", action="store_true")
    parser.add_argument(
        "--job-kind",
        choices=["issue", "followup"],
        help="Serve one queue kind; a follow-up worker avoids waiting behind indexing",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    engine = get_engine()
    stop = threading.Event()
    try:
        while True:
            cleanup_expired(engine)
            worked = False if args.cleanup_only else process_one(engine, kind=args.job_kind)
            if args.once or args.cleanup_only:
                return
            if not worked:
                stop.wait(get_digest_settings().poll_seconds)
    except KeyboardInterrupt:
        return
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
