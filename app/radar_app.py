"""Самостоятельное приложение радара: API + веб-интерфейс, без Postgres и моделей.

    uvicorn app.radar_app:app --host 127.0.0.1 --port 8790

Полный бэкенд Альфа-Хака (новости, RAG, БД) остаётся в app.main; для кейса «Изварино»
достаточно этого приложения — оно работает на файлах срезов и справочниках.

Кэш: index.html всегда свежий, а app.js/app.css подключаются с ?v=<хеш содержимого> —
после выкладки браузер гарантированно берёт новую версию интерфейса.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.radar import router as radar_router

WEB = Path(__file__).parent / "web"
VERSION = "1.1.0"


def asset_version() -> str:
    h = hashlib.sha256()
    for name in ("app.js", "app.css"):
        h.update((WEB / "static" / name).read_bytes())
    return h.hexdigest()[:10]


def render_index() -> str:
    v = asset_version()
    html = (WEB / "index.html").read_text(encoding="utf-8")
    return (html.replace('href="/static/app.css"', f'href="/static/app.css?v={v}"')
                .replace('src="/static/app.js"', f'src="/static/app.js?v={v}"'))


app = FastAPI(title="БИОСБОРКА · Радар перспективных молекул", version=VERSION,
              docs_url="/api/docs", openapi_url="/api/openapi.json")
app.include_router(radar_router)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static/"):
        versioned = "v=" in request.url.query
        response.headers["Cache-Control"] = ("public, max-age=31536000, immutable" if versioned
                                             else "no-cache")
    elif path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/health", tags=["health"])
def health():
    from app.radar import snapshot

    snaps = sorted(p.name for p in snapshot.DEFAULT_OUT.glob("radar_*.json"))
    return {"status": "ok", "version": VERSION, "assets": asset_version(), "snapshots": len(snaps)}


@app.get("/", include_in_schema=False)
def index():
    return HTMLResponse(render_index(), headers={"Cache-Control": "no-cache"})
