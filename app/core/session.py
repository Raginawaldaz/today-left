"""当前登录会话：只保存在进程内存中。"""

from __future__ import annotations

import secrets
import sqlite3
import threading
from dataclasses import dataclass, field

from app.core.crypto import wipe_bytes
from app.core.logging_setup import get_logger
from app.core.vault_lock import VaultLock, release_vault_lock

SESSION_COOKIE = "today_left_session"


class SessionError(Exception):
    """当前没有有效登录会话。"""


@dataclass
class Session:
    account_id: str
    username: str
    token: str
    dek: bytearray
    conn: sqlite3.Connection
    vault_lock: VaultLock | None = None
    lock: threading.RLock = field(default_factory=threading.RLock)
    persist_on_close: bool = True


_current: Session | None = None
_guard = threading.RLock()


def current_session() -> Session | None:
    with _guard:
        return _current


def require_session() -> Session:
    session = current_session()
    if session is None:
        raise SessionError("请先登录")
    return session


def is_logged_in() -> bool:
    return current_session() is not None


def token_matches(token: str | None) -> bool:
    session = current_session()
    if session is None or not token:
        return False
    return secrets.compare_digest(session.token, token)


def start_session(
    account_id: str,
    username: str,
    dek: bytes,
    conn: sqlite3.Connection,
    vault_lock: VaultLock | None = None,
) -> Session:
    global _current
    with _guard:
        previous = _current
        session = Session(
            account_id=account_id,
            username=username,
            token=secrets.token_urlsafe(32),
            dek=bytearray(dek),
            conn=conn,
            vault_lock=vault_lock,
        )
        _current = session
        if previous is not None:
            _close_session(previous, keep_lock=vault_lock)
        return session


def logout_session() -> None:
    with _guard:
        _close_locked()


def _close_locked() -> None:
    global _current
    session = _current
    _current = None
    if session is None:
        return
    _close_session(session, keep_lock=None)


def _close_session(session: Session, keep_lock: VaultLock | None) -> None:
    with session.lock:
        if session.persist_on_close:
            try:
                from app.core.db import persist_session

                persist_session(session)
            except Exception:
                get_logger().exception("vault_persist_on_close_failed")
        try:
            session.conn.close()
        except sqlite3.Error:
            pass
        wipe_bytes(session.dek)
        session.token = ""
        held = session.vault_lock
        session.vault_lock = None
    if held is not None and held is not keep_lock:
        release_vault_lock(held)
