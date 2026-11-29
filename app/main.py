import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api import news, users
from app.api.digest import router as digest_router
from app.api.radar import router as radar_router
from app.config import get_settings
from app.db.session import DatabaseSession, get_engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings()  # Проверка конфигурации до обслуживания запросов.
    try:
        yield
    finally:
        if get_engine.cache_info().currsize:
            get_engine().dispose()
            get_engine.cache_clear()


app = FastAPI(title="БИОСБОРКА: Радар молекул API", version="0.2.0", lifespan=lifespan)
app.include_router(radar_router)
app.include_router(news.router)
app.include_router(users.router)
app.include_router(digest_router)


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(request, exc: SQLAlchemyError):
    # Не логируем текст исключения: SQL/параметры могут содержать данные.
    logger.error("Database operation failed: %s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})


@app.get("/health", tags=["health"])
def health(session: DatabaseSession):
    session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
