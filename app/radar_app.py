"""Самостоятельное приложение радара: API + веб-интерфейс, без Postgres и моделей.

    uvicorn app.radar_app:app --host 127.0.0.1 --port 8790

Полный бэкенд Альфа-Хака (новости, RAG, БД) остаётся в app.main; для кейса «Изварино»
достаточно этого приложения — оно работает на файлах срезов и справочниках.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.radar import router as radar_router

WEB = Path(__file__).parent / "web"
VERSION = "1.0.0"

app = FastAPI(title="БИОСБОРКА · Радар перспективных молекул", version=VERSION,
              docs_url="/api/docs", openapi_url="/api/openapi.json")
app.include_router(radar_router)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")


@app.get("/health", tags=["health"])
def health():
    from app.radar import snapshot

    snaps = sorted(p.name for p in snapshot.DEFAULT_OUT.glob("radar_*.json"))
    return {"status": "ok", "version": VERSION, "snapshots": len(snaps)}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})
