"""Versioned integration API. Model execution belongs exclusively to the worker."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.digest_models import DemoSession
from app.db.session import get_engine
from app.services import digest as service
from app.services.digest_config import get_digest_settings

COOKIE = "digest_session"


class IntegrationRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def boundary(request: Request):
            try:
                if request.method not in {"GET", "HEAD", "OPTIONS"}:
                    if request.headers.get("origin") not in get_digest_settings().allowed_origins:
                        raise service.DigestError("FORBIDDEN_ORIGIN", 403)
                return await handler(request)
            except service.DigestError as error:
                return JSONResponse({"code": error.code}, status_code=error.status)
            except RequestValidationError:
                return JSONResponse({"code": "INVALID_INPUT"}, status_code=422)
            except SQLAlchemyError:
                return JSONResponse({"code": "DATABASE_UNAVAILABLE"}, status_code=503)
            except Exception:
                # Keep unexpected infrastructure/provider details out of public responses too.
                return JSONResponse({"code": "INTEGRATION_ERROR"}, status_code=500)

        return boundary


router = APIRouter(prefix="/api/v1", tags=["digest"], route_class=IntegrationRoute)


def digest_db():
    with Session(get_engine(), expire_on_commit=False) as db, db.begin():
        yield db


Database = Annotated[Session, Depends(digest_db, scope="function")]


def current_actor(request: Request, db: Database):
    return service.actor_for_token(db, request.cookies.get(COOKIE))


CurrentActor = Annotated[service.Actor, Depends(current_actor)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    user_id: UUID


class Empty(Input):
    pass


class Card(Input):
    kind: Literal["card"]
    news_id: UUID


class Question(Input):
    kind: Literal["question"]
    text: str = Field(min_length=1, max_length=4000)
    news_id: UUID | None = None
    intent: Literal["why", "todo", "source"] | None = None


class StatePatch(Input):
    pinned: bool = False
    hidden: bool = False
    feedback: Literal["Полезно", "Не про мой бизнес", "Неточный разбор", "Уже знал(а)"] | None = (
        None
    )


@router.get("/demo/profiles")
def demo_profiles(db: Database):
    return service.profiles(db)


@router.post("/auth/demo")
def demo_login(body: Login, db: Database, response: Response):
    token = service.create_session(db, body.user_id)
    settings = get_digest_settings()
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_hours * 3600,
        path="/api/v1",
    )
    return {"status": "ok"}


@router.post("/auth/logout", status_code=204)
def logout(request: Request, db: Database, response: Response):
    token = request.cookies.get(COOKIE)
    row = db.get(DemoSession, service.token_hash(token)) if token else None
    if row:
        db.delete(row)
    response.delete_cookie(
        COOKIE,
        path="/api/v1",
        httponly=True,
        secure=get_digest_settings().cookie_secure,
        samesite="lax",
    )


@router.get("/me")
def me(actor: CurrentActor):
    return service.me(actor)


@router.post("/companies/{company_id}/issues")
def prepare_issue(
    company_id: str,
    body: Empty,
    db: Database,
    actor: CurrentActor,
    response: Response,
    idempotency_key: IdempotencyKey = None,
):
    issue = service.prepare_issue(db, actor, company_id, idempotency_key)
    result = service.issue_response(db, actor, issue)
    response.status_code = 202 if result["issue"]["job"]["status"] in {"queued", "running"} else 200
    return result


@router.get("/companies/{company_id}/issues")
def list_issues(
    company_id: str,
    db: Database,
    actor: CurrentActor,
    window_hours: Annotated[int, Query(ge=72, le=72)] = 72,
):
    return service.list_issues(db, actor, company_id)


@router.get("/issues/{issue_id}")
def get_issue(issue_id: UUID, db: Database, actor: CurrentActor):
    return service.issue_response(db, actor, service.get_issue(db, actor, issue_id))


@router.post("/issues/{issue_id}/retry", status_code=202)
def retry_issue(
    issue_id: UUID,
    body: Empty,
    db: Database,
    actor: CurrentActor,
    idempotency_key: IdempotencyKey = None,
):
    return service.issue_response(
        db, actor, service.retry_issue(db, actor, issue_id, idempotency_key)
    )


@router.get("/chats/{chat_id}/messages")
def chat_messages(chat_id: UUID, db: Database, actor: CurrentActor):
    return service.chat_response(db, actor, chat_id)


@router.post("/chats/{chat_id}/messages")
def post_message(
    chat_id: UUID,
    body: Annotated[Card | Question, Field(discriminator="kind")],
    db: Database,
    actor: CurrentActor,
    response: Response,
    idempotency_key: IdempotencyKey = None,
):
    result = service.post_message(db, actor, chat_id, body.model_dump(mode="json"), idempotency_key)
    response.status_code = 202 if result["job"] is not None else 200
    return result


@router.get("/jobs/{job_id}")
def get_job(job_id: UUID, db: Database, actor: CurrentActor):
    return service.job_response(db, actor, job_id)


@router.post("/jobs/{job_id}/retry", status_code=202)
def retry_job(
    job_id: UUID,
    body: Empty,
    db: Database,
    actor: CurrentActor,
    idempotency_key: IdempotencyKey = None,
):
    return service.retry_followup(db, actor, job_id, idempotency_key)


@router.patch("/companies/{company_id}/news/{news_id}/state")
def news_state(company_id: str, news_id: UUID, body: StatePatch, db: Database, actor: CurrentActor):
    return service.patch_state(db, actor, company_id, news_id, body.model_dump(exclude_unset=True))


@router.get("/promos")
def promos(
    company_id: str,
    placement: Literal["feed", "chat_sidebar"],
    db: Database,
    actor: CurrentActor,
    issue_id: UUID | None = None,
):
    service.check_company(actor, company_id)
    if issue_id:
        service.get_issue(db, actor, issue_id)
    return {"placement": placement, "items": []}
