"""Worker entry point for the team's prepared PostgreSQL schema."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.ml.backend import load_news, load_profile
from app.ml.delivery import DigestResponse, digest_response
from app.ml.errors import CacheNotReadyError, LLMNotConfiguredError
from app.ml.generation import ModelOutputError
from app.ml.pipeline import run_pipeline
from app.ml.settings import PipelineSettings


class MLJobError(RuntimeError):
    """Safe fields for a failed job; original exception stays server-side."""

    def __init__(self, code, stage, retryable):
        super().__init__(code)
        self.code = code
        self.stage = stage
        self.retryable = retryable

    def as_dict(self):
        return {"code": self.code, "stage": self.stage, "retryable": self.retryable}


@dataclass
class PipelineRun:
    response: DigestResponse
    private_snapshot: dict


def run_for_company(engine, company_id, role, options=None, *, until=None, on_progress=None):
    """Call in a worker AFTER authorization. This function does not authorize users.

    Persist private_snapshot with chat ownership and expiry; expose response only.
    No transaction is held while models or external API run.
    """
    options = options if options is not None else PipelineSettings()
    until = until if until is not None else datetime.now(UTC)
    if until.tzinfo is None or until.utcoffset() is None:
        raise MLJobError("INVALID_INPUT", "snapshot", False)
    stage = "snapshot"

    def progress(result):
        nonlocal stage
        if on_progress is not None:
            on_progress(result)  # Private snapshots, not HTTP/SSE payloads.
        if "digest" in result:
            stage = "delivery"
        elif options.reranker != "none" and "reranker" not in result["retrieval"]:
            stage = "retrieval"
        else:
            stage = "generation" if options.generate else "delivery"

    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                profile = load_profile(connection, company_id, role)
                news = load_news(connection, until - timedelta(hours=72), until)
        stage = "retrieval"
        result = run_pipeline(profile, news, options, on_progress=progress)
        stage = "delivery"
        return PipelineRun(digest_response(result), result)
    except CacheNotReadyError as error:
        raise MLJobError("INDEX_NOT_READY", "retrieval", True) from error
    except ModelOutputError as error:
        raise MLJobError("MODEL_OUTPUT_INVALID", "generation", False) from error
    except httpx.HTTPError as error:
        raise MLJobError("LLM_UNAVAILABLE", "generation", True) from error
    except SQLAlchemyError as error:
        raise MLJobError("DATABASE_UNAVAILABLE", "snapshot", True) from error
    except LLMNotConfiguredError as error:
        raise MLJobError("LLM_NOT_CONFIGURED", "generation", True) from error
    except ValueError as error:
        code = "INVALID_INPUT" if stage == "snapshot" else "ML_STAGE_FAILED"
        raise MLJobError(code, stage, False) from error
