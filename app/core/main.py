"""FastAPI 应用入口。"""

from __future__ import annotations

import mimetypes

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from app.core.accounts import init_store
from app.core.logging_setup import get_logger, setup_logging
from app.core.paths import static_dir
from app.pet.bridge import PET_TOKEN_HEADER, pet_token_matches
from app.routers import auth, desktop, extract, pet, projects, settings, tasks, weekly_report
from app.core.session import SESSION_COOKIE, SessionError, logout_session, token_matches

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")

API_HEADER = "X-Today-Left"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
PUBLIC_API_PATHS = {
    "/api/auth/status",
    "/api/auth/register",
    "/api/auth/login",
    "/api/auth/remembered",
}


class LocalGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        host = (request.headers.get("host") or "").split(":")[0].lower()
        if host and host not in ALLOWED_HOSTS and host != "testserver":
            return JSONResponse({"detail": "拒绝非本机访问"}, status_code=403)
        if request.url.path.startswith("/api/"):
            if request.headers.get(API_HEADER) != "1":
                return JSONResponse({"detail": "缺少本机请求标记"}, status_code=403)
            if _pet_token_allows(request):
                return await call_next(request)
            if request.url.path not in PUBLIC_API_PATHS:
                token = request.cookies.get(SESSION_COOKIE)
                if not token_matches(token):
                    return JSONResponse({"detail": "请先登录"}, status_code=401)
        return await call_next(request)


def _pet_token_allows(request: Request) -> bool:
    """桌宠令牌只能打开 /api/pet 接口，不能代替登录 Cookie 访问其他接口。"""
    path = request.url.path
    if path != "/api/pet" and not path.startswith("/api/pet/"):
        return False
    return pet_token_matches(request.headers.get(PET_TOKEN_HEADER))


def create_app() -> FastAPI:
    setup_logging()
    logout_session()
    init_store()
    app = FastAPI(title="today-left", docs_url=None, redoc_url=None)
    app.add_middleware(LocalGuardMiddleware)

    @app.exception_handler(SessionError)
    async def handle_session_error(_request: Request, exc: SessionError) -> JSONResponse:
        return JSONResponse({"detail": str(exc) or "请先登录"}, status_code=401)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, HTTPException):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        if isinstance(exc, RequestValidationError):
            return await request_validation_exception_handler(request, exc)
        get_logger().error("unhandled_error type=%s", type(exc).__name__, exc_info=True)
        return JSONResponse({"detail": "服务器内部错误"}, status_code=500)

    app.include_router(auth.router)
    app.include_router(projects.router)
    app.include_router(tasks.router)
    app.include_router(settings.router)
    app.include_router(desktop.router)
    app.include_router(extract.router)
    app.include_router(weekly_report.router)
    app.include_router(pet.router)

    static = static_dir()
    static.mkdir(parents=True, exist_ok=True)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static / "index.html")

    app.mount("/static", StaticFiles(directory=str(static)), name="static")
    return app


app = create_app()
