"""Real PostgreSQL integration with synthetic profiles and substituted ML calls."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session
from test_data_import import add_company
from test_postgres import migrated_connection  # noqa: F401, F811 -- fixture

from app.api.digest import digest_db
from app.db.digest_models import DemoSession, DigestChat, DigestIssue, DigestJob, DigestMessage
from app.db.models import News, User
from app.db.session import get_session
from app.main import app
from app.ml.bridge import MLJobError
from app.ml.delivery import DigestResponse, FollowupResponse
from app.services import digest as service
from app.workers import digest as worker

pytestmark = pytest.mark.integration
ORIGIN = {"Origin": "http://testserver"}
NOW = datetime(2026, 10, 24, 9, tzinfo=UTC)


@pytest.fixture
def stack(migrated_connection, monkeypatch):  # noqa: F811 -- imported pytest fixture
    connection, _ = migrated_connection
    schema = connection.scalar(text("SELECT current_schema()"))
    connection.commit()
    engine = create_engine(
        connection.engine.url, connect_args={"options": f"-csearch_path={schema},public"}
    )
    monkeypatch.setattr(service, "utcnow", lambda: NOW)
    with Session(engine) as db, db.begin():
        add_company(db, "U_test", okved="46.71", revenue=30_000_000_000)
        add_company(db, "U_other", okved="42.99", revenue=25_000_000_000)
        users = [
            User(
                id=uuid4(),
                synthetic_company_id=company,
                display_name="Синтетический профиль",
                role=role,
                context={"demo": True},
            )
            for company, role in [
                ("U_test", "генеральный директор"),
                ("U_test", "финансовый директор"),
                ("U_other", "генеральный директор"),
                ("U_test", "генеральный директор"),
            ]
        ]
        db.add_all(users)
        ids = [user.id for user in users]
        for index in range(3):
            db.add(
                News(
                    id=uuid4(),
                    title=f"Синтетическая новость {index}",
                    text="Точная тестовая цитата.",
                    source="synthetic",
                    url=f"https://example.test/{index}",
                    published_at=NOW,
                )
            )

    def override_db():
        with Session(engine, expire_on_commit=False) as db, db.begin():
            yield db

    app.dependency_overrides[digest_db] = override_db
    app.dependency_overrides[get_session] = override_db
    with TestClient(app) as client:
        yield SimpleNamespace(engine=engine, client=client, users=ids)
    app.dependency_overrides.clear()
    engine.dispose()


def login(stack, index=0):
    response = stack.client.post(
        "/api/v1/auth/demo", json={"user_id": str(stack.users[index])}, headers=ORIGIN
    )
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    return stack.client


def prepare(client, key="prepare"):
    response = client.post(
        "/api/v1/companies/U_test/issues", json={}, headers={**ORIGIN, "Idempotency-Key": key}
    )
    assert response.status_code in {200, 202}, response.text
    return response.json()


def fake_issue(engine, company, role, cutoff):
    with Session(engine) as db:
        # The worker has released its claim transaction before invoking ML.
        db.scalars(select(DigestJob).with_for_update(nowait=True)).all()
        news = [
            {
                "id": str(row.id),
                "title": row.title,
                "text": row.text,
                "source": row.source,
                "url": row.url,
                "published_at": row.published_at.isoformat(),
            }
            for row in db.scalars(select(News).order_by(News.id))
        ]
    items = [
        {
            "news_id": row["id"],
            "rank": index + 1,
            **{name: row[name] for name in ("title", "source", "url", "published_at")},
            "analysis": {
                "source_quote": row["text"],
                "why_relevant": "Тест интерфейса, не анализ.",
                "risks": [],
                "opportunities": [],
                "checks": ["Тест"],
            }
            if index < 2
            else None,
        }
        for index, row in enumerate(news)
    ]
    public = DigestResponse(
        company_id=company,
        recipient_role=role,
        generated_at=cutoff,
        status="ready",
        items=items,
        ai_generated=True,
    )
    snapshot = {
        "profile": {
            "selected_company_id": company,
            "recipient_role": role,
            "profile_hash": "synthetic",
        },
        "news": news,
        "retrieval": {"items": [{"news_id": row["id"]} for row in news]},
        "private_marker": "NEVER_EXPOSE_THIS",
    }
    return SimpleNamespace(response=public, private_snapshot=snapshot)


def fake_followup(snapshot, question, history, *, news_id=None, intent=None):
    source = next(
        (row for row in snapshot["news"] if row["id"] == str(news_id)), snapshot["news"][0]
    )
    return FollowupResponse(
        company_id=snapshot["profile"]["selected_company_id"],
        recipient_role=snapshot["profile"]["recipient_role"],
        status="answered",
        answer="Синтетический ответ.",
        citations=[{"news_id": source["id"], "source_quote": source["text"]}],
    )


def ready(stack):
    client = login(stack)
    issue = prepare(client)["issue"]
    assert worker.process_one(stack.engine, issue_runner=fake_issue, with_heartbeat=False)
    response = client.get(f"/api/v1/issues/{issue['issue_id']}")
    assert response.status_code == 200, response.text
    return client, response.json()


def question(client, chat, key="question", value="Что проверить?"):
    return client.post(
        f"/api/v1/chats/{chat}/messages",
        json={"kind": "question", "text": value},
        headers={**ORIGIN, "Idempotency-Key": key},
    )


def count(engine, model):
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(model))


def test_demo_session_origin_scope_logout_and_legacy_api(stack):
    client = stack.client
    assert client.get("/api/v1/me").status_code == 401
    assert len(client.get("/api/v1/demo/profiles").json()["profiles"]) == 4
    assert (
        client.post(
            "/api/v1/auth/demo",
            json={"user_id": str(stack.users[0])},
            headers={"Origin": "https://attacker.test"},
        ).status_code
        == 403
    )
    login(stack)
    me = client.get("/api/v1/me").json()
    assert me["today"] == "2026-10-24" and len(me["companies"]) == 1
    assert me["companies"][0]["recipient_role"] == "CEO"
    assert "context" not in me["user"]
    assert client.get("/health").json()["database"] == "ok"
    assert isinstance(client.get("/news").json(), list)
    assert len(client.get("/dev/users").json()) == 4
    assert client.post("/api/v1/auth/logout", headers=ORIGIN).status_code == 204
    assert client.get("/api/v1/me").status_code == 401
    assert count(stack.engine, DemoSession) == 0


def test_issue_unique_role_filtered_and_worker_atomic_delivery(stack):
    client = login(stack)
    a, b = prepare(client), prepare(client, "different-key")
    assert a["issue"]["issue_id"] == b["issue"]["issue_id"]
    assert a["delivery"] is None and a["issue"]["job"]["status"] == "queued"
    assert count(stack.engine, DigestIssue) == count(stack.engine, DigestJob) == 1
    assert worker.process_one(stack.engine, issue_runner=fake_issue, with_heartbeat=False)
    result = client.get(f"/api/v1/issues/{a['issue']['issue_id']}").json()
    assert result["delivery"]["status"] == "ready" and result["issue"]["chat"]
    assert "NEVER_EXPOSE_THIS" not in str(result)
    assert "private_snapshot" not in result
    client.get(f"/api/v1/issues/{a['issue']['issue_id']}")
    assert count(stack.engine, DigestChat) == count(stack.engine, DigestMessage) == 1
    login(stack, 1)
    assert client.get(f"/api/v1/issues/{a['issue']['issue_id']}").status_code == 404
    assert client.get("/api/v1/companies/U_test/issues").json()["issues"] == []
    assert (
        client.post(
            "/api/v1/companies/U_other/issues",
            json={},
            headers={**ORIGIN, "Idempotency-Key": "foreign"},
        ).status_code
        == 404
    )


def test_cards_async_question_idempotency_and_completed_history(stack):
    client, result = ready(stack)
    chat = result["issue"]["chat"]["chat_id"]
    card = {"kind": "card", "news_id": result["delivery"]["items"][1]["news_id"]}
    for _ in range(2):
        response = client.post(f"/api/v1/chats/{chat}/messages", json=card, headers=ORIGIN)
        assert response.status_code == 200 and response.json()["job"] is None
    assert count(stack.engine, DigestMessage) == 2
    bad_card = {"kind": "card", "news_id": result["delivery"]["items"][2]["news_id"]}
    assert (
        client.post(f"/api/v1/chats/{chat}/messages", json=bad_card, headers=ORIGIN).status_code
        == 409
    )
    response = question(client, chat)
    assert response.status_code == 202
    job = response.json()["job"]["job_id"]
    assert question(client, chat).json()["job"]["job_id"] == job
    assert question(client, chat, value="Другое тело").json()["code"] == "IDEMPOTENCY_CONFLICT"
    assert question(client, chat, key="parallel").json()["code"] == "FOLLOWUP_IN_PROGRESS"
    assert client.get(f"/api/v1/jobs/{job}").json()["messages"] == []
    calls = []

    def runner(snapshot, value, history, **focus):
        calls.append((value, history))
        return fake_followup(snapshot, value, history, **focus)

    worker.process_one(stack.engine, followup_runner=runner, with_heartbeat=False)
    completed = client.get(f"/api/v1/jobs/{job}").json()
    assert completed["status"] == "succeeded" and len(completed["messages"]) == 1
    assert completed["messages"][0]["job_id"] == job
    assert calls == [("Что проверить?", [])]
    assert question(client, chat, key="second", value="Следующий вопрос").status_code == 202
    worker.process_one(stack.engine, followup_runner=runner, with_heartbeat=False)
    assert [row["role"] for row in calls[-1][1]] == ["user", "assistant"]
    assert calls[-1][0] not in [row["content"] for row in calls[-1][1]]


def test_failure_retry_keeps_question_and_does_not_leak_details(stack):
    client, result = ready(stack)
    chat = result["issue"]["chat"]["chat_id"]
    job_id = question(client, chat).json()["job"]["job_id"]

    def fail(*args, **kwargs):
        raise MLJobError("LLM_UNAVAILABLE", "generation", True) from ValueError(
            "PRIVATE_PROVIDER_KEY"
        )

    worker.process_one(stack.engine, followup_runner=fail, with_heartbeat=False)
    failed = client.get(f"/api/v1/jobs/{job_id}")
    assert failed.json()["status"] == "failed" and "PRIVATE" not in failed.text
    assert count(stack.engine, DigestMessage) == 2  # issue + preserved question
    for _ in range(2):
        retry = client.post(
            f"/api/v1/jobs/{job_id}/retry", json={}, headers={**ORIGIN, "Idempotency-Key": "retry"}
        )
        assert retry.status_code == 202
    worker.process_one(stack.engine, followup_runner=fake_followup, with_heartbeat=False)
    assert count(stack.engine, DigestMessage) == 3


def test_missing_llm_key_can_be_retried_after_server_configuration(stack, monkeypatch):
    monkeypatch.setenv("ML_GENERATE", "true")
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    client = login(stack)
    identifier = prepare(client)["issue"]["issue_id"]
    assert worker.process_one(stack.engine, with_heartbeat=False, kind="issue")
    failed = client.get(f"/api/v1/issues/{identifier}").json()
    assert failed["issue"]["job"]["error"] == {
        "code": "LLM_NOT_CONFIGURED",
        "stage": "generation",
        "retryable": True,
    }
    assert failed["delivery"] is None
    retry = client.post(
        f"/api/v1/issues/{identifier}/retry",
        json={},
        headers={**ORIGIN, "Idempotency-Key": "configured-retry"},
    )
    assert retry.status_code == 202
    # The API retry path is tested with a substituted model, never a paid real call.
    assert worker.process_one(stack.engine, issue_runner=fake_issue, with_heartbeat=False)
    ready_issue = client.get(f"/api/v1/issues/{identifier}").json()
    assert ready_issue["issue"]["job"]["status"] == "succeeded"
    assert ready_issue["delivery"]["status"] == "ready"


def test_selected_news_and_intent_reach_worker_and_survive_switching_cards(stack):
    client, result = ready(stack)
    chat = result["issue"]["chat"]["chat_id"]
    first, second = [row["news_id"] for row in result["delivery"]["items"][:2]]
    calls = []

    def runner(snapshot, value, history, **focus):
        calls.append((history, focus))
        return fake_followup(snapshot, value, history, **focus)

    for index, selected in enumerate([first, second]):
        response = client.post(
            f"/api/v1/chats/{chat}/messages",
            json={
                "kind": "question",
                "text": "Что проверить?",
                "news_id": selected,
                "intent": "todo",
            },
            headers={**ORIGIN, "Idempotency-Key": f"selected-{index}"},
        )
        assert response.status_code == 202
        worker.process_one(stack.engine, followup_runner=runner, with_heartbeat=False)
        completed = client.get(f"/api/v1/jobs/{response.json()['job']['job_id']}").json()
        assert completed["status"] == "succeeded"
        assert completed["messages"][0]["news_id"] == selected
    assert calls[0] == ([], {"news_id": UUID(first), "intent": "todo"})
    assert calls[1][1] == {"news_id": UUID(second), "intent": "todo"}
    assert [row["role"] for row in calls[1][0]] == ["user", "assistant"]
    assert all(row["news_id"] == first and row["intent"] == "todo" for row in calls[1][0])


def test_followup_worker_skips_earlier_issue_preparation(stack):
    client, result = ready(stack)
    chat = result["issue"]["chat"]["chat_id"]
    login(stack, 1)  # Same company, CFO: a separate cold issue enters the queue first.
    cold_issue = prepare(client, key="cold-cfo")["issue"]["job"]["job_id"]
    login(stack, 0)
    followup = question(client, chat, key="isolated-followup").json()["job"]["job_id"]
    assert worker.process_one(
        stack.engine, kind="followup", followup_runner=fake_followup, with_heartbeat=False
    )
    assert client.get(f"/api/v1/jobs/{followup}").json()["status"] == "succeeded"
    with Session(stack.engine) as db:
        assert db.get(DigestJob, UUID(cold_issue)).status == "queued"
    assert worker.claim_next(stack.engine, kind="followup") is None
    assert worker.claim_next(stack.engine, kind="issue").identifier == UUID(cold_issue)


def test_archive_ttl_owner_checks_and_cleanup_tombstones(stack, monkeypatch):
    client, result = ready(stack)
    chat_id = result["issue"]["chat"]["chat_id"]
    issue_id = result["issue"]["issue_id"]
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=13))
    assert client.get(f"/api/v1/chats/{chat_id}/messages").status_code == 401  # session expired
    login(stack)
    assert client.get(f"/api/v1/chats/{chat_id}/messages").json()["chat"]["can_post"] is True
    assert question(client, chat_id).status_code == 202
    worker.process_one(stack.engine, followup_runner=fake_followup, with_heartbeat=False)
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=72))
    login(stack)
    assert client.get(f"/api/v1/chats/{chat_id}/messages").status_code == 410
    assert client.get(f"/api/v1/issues/{issue_id}").json()["issue"]["chat"]["can_post"] is False
    assert question(client, chat_id, key="expired-post").json()["code"] == "CHAT_EXPIRED"
    worker.cleanup_expired(stack.engine)
    assert count(stack.engine, DigestMessage) == 0 and count(stack.engine, DigestChat) == 1
    assert client.get(f"/api/v1/issues/{issue_id}").json()["issue"]["chat"]["chat_id"] == chat_id
    login(stack, 2)
    assert client.get(f"/api/v1/chats/{chat_id}/messages").status_code == 404
    with Session(stack.engine) as db:
        assert db.get(DigestIssue, UUID(issue_id)).private_snapshot is None


def test_partial_news_state_and_no_real_ads(stack):
    client, result = ready(stack)
    news_id = result["delivery"]["items"][0]["news_id"]
    url = f"/api/v1/companies/U_test/news/{news_id}/state"
    assert client.patch(url, json={"pinned": True}, headers=ORIGIN).json()["pinned"] is True
    state = client.patch(url, json={"hidden": True}, headers=ORIGIN).json()
    assert state["pinned"] and state["hidden"]
    assert client.get("/api/v1/promos?company_id=U_test&placement=feed").json()["items"] == []


def test_concurrent_issue_creation_and_skip_locked_claims(stack):
    def create(index):
        with Session(stack.engine) as db, db.begin():
            actor = service.actor_for_user(db, stack.users[0])
            return service.prepare_issue(db, actor, "U_test", f"concurrent-{index}").id

    with ThreadPoolExecutor(max_workers=2) as pool:
        identifiers = list(pool.map(create, range(2)))
    assert identifiers[0] == identifiers[1]
    assert count(stack.engine, DigestIssue) == count(stack.engine, DigestJob) == 1
    with Session(stack.engine) as db, db.begin():
        actor = service.actor_for_user(db, stack.users[1])
        service.prepare_issue(db, actor, "U_test", "second-role")
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: worker.claim_next(stack.engine), range(2)))
    assert len({claim.identifier for claim in claims}) == 2


def test_lease_expiry_fences_stale_publication_without_paid_retry(stack, monkeypatch):
    prepare(login(stack))
    claim = worker.claim_next(stack.engine)
    data = worker.load_inputs(stack.engine, claim)
    result = fake_issue(stack.engine, data["company_id"], data["role"], data["cutoff"])
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=1))
    assert worker.claim_next(stack.engine) is None
    with pytest.raises(worker.LeaseLost):
        worker.publish(stack.engine, claim, result)
    with Session(stack.engine) as db:
        job = db.get(DigestJob, claim.identifier)
        assert job.status == "failed" and job.error_json["code"] == "WORKER_OUTCOME_UNKNOWN"
        assert job.error_json["retryable"] is False
        assert db.get(DigestIssue, job.issue_id).delivery_json is None


def test_issue_retry_keeps_original_cutoff(stack, monkeypatch):
    client = login(stack)
    result = prepare(client)
    identifier = result["issue"]["issue_id"]

    def fail(*args):
        raise MLJobError("INDEX_NOT_READY", "retrieval", True)

    worker.process_one(stack.engine, issue_runner=fail, with_heartbeat=False)
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=1))
    retry = client.post(
        f"/api/v1/issues/{identifier}/retry",
        json={},
        headers={**ORIGIN, "Idempotency-Key": "issue-retry"},
    )
    assert retry.status_code == 202
    with Session(stack.engine) as db:
        assert db.get(DigestIssue, UUID(identifier)).cutoff == NOW


def test_simultaneous_followups_are_serialized_by_chat(stack):
    _, result = ready(stack)
    chat = UUID(result["issue"]["chat"]["chat_id"])

    def submit(index):
        try:
            with Session(stack.engine) as db, db.begin():
                actor = service.actor_for_user(db, stack.users[0])
                service.post_message(
                    db,
                    actor,
                    chat,
                    {
                        "kind": "question",
                        "text": f"Вопрос {index}",
                        "news_id": None,
                        "intent": None,
                    },
                    f"parallel-{index}",
                )
                return "accepted"
        except service.DigestError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, range(2)))
    assert sorted(results) == ["FOLLOWUP_IN_PROGRESS", "accepted"]
    assert count(stack.engine, DigestMessage) == 2


@pytest.mark.parametrize("start_in_archive", [False, True])
def test_followup_and_next_question_both_work_after_midnight(stack, monkeypatch, start_in_archive):
    _, result = ready(stack)
    current = [NOW + timedelta(hours=11, minutes=59, seconds=55)]
    monkeypatch.setattr(service, "utcnow", lambda: current[0])
    client = login(stack)
    chat = result["issue"]["chat"]["chat_id"]
    job = question(client, chat).json()["job"]["job_id"]
    if start_in_archive:
        current[0] += timedelta(seconds=10)

    def reply(snapshot, value, history, **focus):
        current[0] += timedelta(seconds=10)
        return fake_followup(snapshot, value, history, **focus)

    worker.process_one(stack.engine, followup_runner=reply, with_heartbeat=False)
    value = client.get(f"/api/v1/jobs/{job}").json()
    assert value["status"] == "succeeded"
    assert len(value["messages"]) == 1 and count(stack.engine, DigestMessage) == 3
    assert client.get(f"/api/v1/chats/{chat}/messages").json()["chat"]["can_post"] is True
    assert question(client, chat, key="new-day").status_code == 202
    worker.process_one(stack.engine, followup_runner=fake_followup, with_heartbeat=False)
    assert count(stack.engine, DigestMessage) == 5


@pytest.mark.parametrize(
    "age",
    [timedelta(hours=24), timedelta(hours=48), timedelta(hours=72) - timedelta(microseconds=1)],
)
def test_chat_accepts_new_question_on_every_live_day(stack, monkeypatch, age):
    _, result = ready(stack)
    chat = result["issue"]["chat"]["chat_id"]
    monkeypatch.setattr(service, "utcnow", lambda: NOW + age)
    client = login(stack)
    assert client.get(f"/api/v1/chats/{chat}/messages").json()["chat"]["can_post"] is True
    response = question(client, chat)
    assert response.status_code == 202
    worker.process_one(stack.engine, followup_runner=fake_followup, with_heartbeat=False)
    assert (
        client.get(f"/api/v1/jobs/{response.json()['job']['job_id']}").json()["status"]
        == "succeeded"
    )


def test_later_created_chat_remains_listed_until_its_own_expiry(stack, monkeypatch):
    _, result = ready(stack)
    issue_id = result["issue"]["issue_id"]
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=1))
    client = login(stack, 3)
    chat = client.get(f"/api/v1/issues/{issue_id}").json()["issue"]["chat"]["chat_id"]
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=72, minutes=30))
    worker.cleanup_expired(stack.engine)
    client = login(stack, 3)
    issues = client.get("/api/v1/companies/U_test/issues").json()["issues"]
    assert [i["issue_id"] for i in issues] == [issue_id]
    assert issues[0]["chat"]["can_post"] is True
    submitted = question(client, chat)
    assert submitted.status_code == 202
    worker.process_one(stack.engine, followup_runner=fake_followup, with_heartbeat=False)
    assert (
        client.get(f"/api/v1/jobs/{submitted.json()['job']['job_id']}").json()["status"]
        == "succeeded"
    )
    login(stack, 0)
    assert client.get("/api/v1/companies/U_test/issues").json()["issues"] == []


def test_accepted_followup_still_cannot_publish_after_ttl(stack, monkeypatch):
    client, result = ready(stack)
    chat = result["issue"]["chat"]["chat_id"]
    job = question(client, chat).json()["job"]["job_id"]
    current = [NOW + timedelta(hours=72) - timedelta(seconds=5)]
    monkeypatch.setattr(service, "utcnow", lambda: current[0])

    def reply(snapshot, value, history, **focus):
        current[0] += timedelta(seconds=10)
        return fake_followup(snapshot, value, history, **focus)

    worker.process_one(stack.engine, followup_runner=reply, with_heartbeat=False)
    with Session(stack.engine) as db:
        failed = db.get(DigestJob, UUID(job))
        assert failed.status == "failed" and failed.error_json["code"] == "CHAT_EXPIRED"
    assert count(stack.engine, DigestMessage) == 2


def test_snapshot_cleanup_keeps_context_for_other_live_owner(stack, monkeypatch):
    _, result = ready(stack)
    identifier = result["issue"]["issue_id"]
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=1))
    other = login(stack, 3)
    assert other.get(f"/api/v1/issues/{identifier}").json()["issue"]["chat"]
    assert count(stack.engine, DigestChat) == 2
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=72, minutes=30))
    worker.cleanup_expired(stack.engine)
    with Session(stack.engine) as db:
        assert db.get(DigestIssue, UUID(identifier)).private_snapshot is not None
    assert count(stack.engine, DigestMessage) == 1
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=74))
    worker.cleanup_expired(stack.engine)
    with Session(stack.engine) as db:
        assert db.get(DigestIssue, UUID(identifier)).private_snapshot is None
    assert count(stack.engine, DigestChat) == 2 and count(stack.engine, News) == 3


def test_foreign_scope_result_is_never_published(stack):
    client = login(stack)
    identifier = prepare(client)["issue"]["issue_id"]

    def foreign(engine, company, role, cutoff):
        value = fake_issue(engine, company, role, cutoff)
        value.response = value.response.model_copy(update={"company_id": "U_other"})
        return value

    worker.process_one(stack.engine, issue_runner=foreign, with_heartbeat=False)
    value = client.get(f"/api/v1/issues/{identifier}").json()
    assert value["issue"]["job"]["status"] == "failed" and value["delivery"] is None
    assert count(stack.engine, DigestChat) == 0


def test_unexpected_new_api_error_has_safe_envelope(stack, monkeypatch):
    client = login(stack)

    def fail(actor):
        raise RuntimeError("PRIVATE_INTERNAL_DETAILS")

    monkeypatch.setattr(service, "me", fail)
    response = client.get("/api/v1/me")
    assert response.status_code == 500 and response.json() == {"code": "INTEGRATION_ERROR"}
    assert client.get("/health").status_code == 200


def test_no_chat_snapshot_expires_without_deleting_public_news(stack, monkeypatch):
    client = login(stack)
    identifier = prepare(client)["issue"]["issue_id"]

    def sources_only(engine, company, role, cutoff):
        value = fake_issue(engine, company, role, cutoff)
        value.response = value.response.model_copy(
            update={
                "status": "retrieval_only",
                "ai_generated": False,
                "items": [
                    item.model_copy(update={"analysis": None}) for item in value.response.items
                ],
            }
        )
        return value

    worker.process_one(stack.engine, issue_runner=sources_only, with_heartbeat=False)
    assert count(stack.engine, DigestChat) == 0
    monkeypatch.setattr(service, "utcnow", lambda: NOW + timedelta(hours=73))
    worker.cleanup_expired(stack.engine)
    with Session(stack.engine) as db:
        issue = db.get(DigestIssue, UUID(identifier))
        assert issue.private_snapshot is None and issue.delivery_json["status"] == "retrieval_only"
    assert count(stack.engine, News) == 3
