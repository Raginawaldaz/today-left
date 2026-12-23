"""FastAPI 应用入口。"""

from __future__ import annotations

import mimetypes

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app import db
from app.paths import static_dir
from app.routers import extract, projects, settings, tasks

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")

API_HEADER = "X-Today-Left"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


class LocalGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        host = (request.headers.get("host") or "").split(":")[0].lower()
        if host and host not in ALLOWED_HOSTS and host != "testserver":
            return JSONResponse({"detail": "拒绝非本机访问"}, status_code=403)
        if request.url.path.startswith("/api/"):
            if request.headers.get(API_HEADER) != "1":
                return JSONResponse({"detail": "缺少本机请求标记"}, status_code=403)
        return await call_next(request)


def create_app() -> FastAPI:
    db.init_db()
    app = FastAPI(title="today-left", docs_url=None, redoc_url=None)
    app.add_middleware(LocalGuardMiddleware)
    app.include_router(projects.router)
    app.include_router(tasks.router)
    app.include_router(settings.router)
    app.include_router(extract.router)

    static = static_dir()
    static.mkdir(parents=True, exist_ok=True)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static / "index.html")

    app.mount("/static", StaticFiles(directory=str(static)), name="static")
    return app


app = create_app()
