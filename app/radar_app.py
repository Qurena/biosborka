"""Самостоятельное приложение радара: API + веб-интерфейс, без Postgres и моделей.

    uvicorn app.radar_app:app --host 127.0.0.1 --port 8790

Полный бэкенд Альфа-Хака (новости, RAG, БД) остаётся в app.main; для кейса «Изварино»
достаточно этого приложения — оно работает на файлах срезов и справочниках.

Кэш: index.html всегда свежий, а app.js/app.css подключаются с ?v=<хеш содержимого> —
после выкладки браузер гарантированно берёт новую версию интерфейса.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.radar import prewarm as radar_api_prewarm
from app.api.radar import router as radar_router

WEB = Path(__file__).parent / "web"
VERSION = "1.1.0"


def revision() -> str:
    """Коммит сборки: файл REVISION (пишет deploy.sh) или git в рабочей копии."""
    import os
    import subprocess

    env = os.environ.get("RADAR_REVISION")
    if env:
        return env
    rev_file = Path(__file__).resolve().parents[1] / "REVISION"
    if rev_file.exists():
        return rev_file.read_text(encoding="utf-8").strip()
    try:
        return (
            subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=3,
                cwd=Path(__file__).resolve().parents[1],
            ).stdout.strip()
            or "unknown"
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def asset_version() -> str:
    h = hashlib.sha256()
    for name in ("app.js", "app.css"):
        h.update((WEB / "static" / name).read_bytes())
    return h.hexdigest()[:10]


def render_index() -> str:
    v = asset_version()
    html = (WEB / "index.html").read_text(encoding="utf-8")
    return html.replace('href="/static/app.css"', f'href="/static/app.css?v={v}"').replace(
        'src="/static/app.js"', f'src="/static/app.js?v={v}"'
    )


app = FastAPI(
    title="БИОСБОРКА · Радар перспективных молекул",
    version=VERSION,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
app.include_router(radar_router)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
# Сжатие на стороне приложения: app.js и стили nginx отдавал без сжатия (216 КБ).
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)


@app.on_event("startup")
def _prewarm() -> None:
    threading.Thread(target=radar_api_prewarm, daemon=True).start()


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static/"):
        versioned = "v=" in request.url.query
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if versioned else "no-cache"
        )
    elif path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/health", tags=["health"])
def health():
    from app.radar import snapshot
    from app.radar.scale import WEIGHTS_VERSION
    from app.radar.scoring import METHOD_VERSION

    snaps = sorted(p.name for p in snapshot.DEFAULT_OUT.glob("radar_*.json"))
    return {
        "status": "ok",
        "version": VERSION,
        "assets": asset_version(),
        "commit": revision(),
        "method": METHOD_VERSION,
        "weights": WEIGHTS_VERSION,
        "snapshots": len(snaps),
        "snapshot_ids": snaps,
    }


@app.get("/", include_in_schema=False)
def index():
    return HTMLResponse(render_index(), headers={"Cache-Control": "no-cache"})
