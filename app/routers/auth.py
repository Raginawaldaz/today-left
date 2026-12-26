"""注册、登录、退出与会话状态。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from app.core import db
from app.core.accounts import (
    AccountError,
    authenticate,
    discard_unfinished_registration,
    has_accounts,
    normalize_username,
    register_account,
)
from app.core.logging_setup import get_logger
from app.agent.job import cancel_job, clear_task_jobs
from app.agent.textgen import cancel_text_jobs
from app.core.remember_login import apply_remember_choice, remembered_login_payload
from app.core.schemas import AuthStatusOut, LoginRequest, RegisterRequest, RememberedLoginOut
from app.core.session import (
    SESSION_COOKIE,
    SessionError,
    current_session,
    logout_session,
    start_session,
)
from app.core.vault_lock import (
    VaultBusyError,
    VaultLock,
    acquire_vault_lock,
    release_vault_lock,
    vault_busy_message,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _status_payload() -> dict:
    session = current_session()
    if session is None:
        return {"logged_in": False, "username": None, "has_accounts": has_accounts()}
    return {"logged_in": True, "username": session.username, "has_accounts": True}


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="strict",
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def _release_unused_vault_lock(account_id: str, vault_lock: VaultLock) -> None:
    current = current_session()
    if current is not None and current.account_id == account_id:
        if current.vault_lock is vault_lock:
            return
    release_vault_lock(vault_lock)


def _begin_session(account: dict, dek: bytes, username: str, *, create: bool) -> None:
    account_id = str(account["id"])
    vault_lock = acquire_vault_lock(account_id)
    if vault_lock is None:
        raise VaultBusyError(vault_busy_message())
    try:
        conn = db.open_account_db(account_id, dek, create=create)
    except Exception:
        _release_unused_vault_lock(account_id, vault_lock)
        raise
    try:
        session = start_session(account_id, username, dek, conn, vault_lock=vault_lock)
        stored = db.load_account_username()
        if stored:
            session.username = stored
        else:
            db.save_account_username(username)
            session.username = username
    except Exception:
        logout_session()
        raise


@router.get("/status", response_model=AuthStatusOut)
def auth_status() -> dict:
    return _status_payload()


@router.get("/remembered", response_model=RememberedLoginOut)
def remembered_login() -> dict:
    return remembered_login_payload()


def _abort_failed_register(account_id: str | None) -> None:
    if not account_id:
        return
    try:
        discard_unfinished_registration(account_id)
    except Exception:
        get_logger().exception("register_rollback_failed")


@router.post("/register", response_model=AuthStatusOut)
def register(payload: RegisterRequest, response: Response) -> dict:
    if payload.password != payload.password_confirm:
        raise HTTPException(status_code=422, detail="两次输入的密码不一致")
    account_id: str | None = None
    try:
        account, dek = register_account(payload.username, payload.password)
        account_id = str(account["id"])
        _begin_session(account, dek, normalize_username(payload.username), create=True)
    except AccountError as exc:
        _abort_failed_register(account_id)
        status = 409 if str(exc) == "用户名已存在" else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    except VaultBusyError as exc:
        _abort_failed_register(account_id)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SessionError as exc:
        _abort_failed_register(account_id)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        _abort_failed_register(account_id)
        raise
    session = current_session()
    assert session is not None
    _set_session_cookie(response, session.token)
    apply_remember_choice(payload.remember, session.username, payload.password)
    return _status_payload()


@router.post("/login", response_model=AuthStatusOut)
def login(payload: LoginRequest, response: Response) -> dict:
    try:
        account, dek = authenticate(payload.username, payload.password)
        _begin_session(account, dek, normalize_username(payload.username), create=False)
    except AccountError as exc:
        detail = str(exc)
        status = 400 if detail == "无法打开该账户的数据" else 401
        raise HTTPException(status_code=status, detail=detail) from exc
    except VaultBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SessionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session = current_session()
    assert session is not None
    _set_session_cookie(response, session.token)
    apply_remember_choice(payload.remember, session.username, payload.password)
    return _status_payload()


@router.post("/logout", response_model=AuthStatusOut)
def logout(response: Response) -> dict:
    cancel_job()
    cancel_text_jobs()
    clear_task_jobs()
    logout_session()
    _clear_session_cookie(response)
    return _status_payload()
