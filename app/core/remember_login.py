"""记住登录凭据：用 Windows DPAPI 加密后供登录页自动填充。"""

from __future__ import annotations

import ctypes
import json
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.core.paths import remember_login_path

WINDOWS_PLATFORM = "win32"
CRYPTPROTECT_UI_FORBIDDEN = 0x01
USERNAME_MAX = 32
PASSWORD_MAX = 128


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def save_remembered_login(username: str, password: str) -> bool:
    """加密保存用户名和密码。失败时不落明文。"""
    name = username.strip()
    if not name or not password:
        return False
    if len(name) > USERNAME_MAX or len(password) > PASSWORD_MAX:
        return False
    payload = json.dumps(
        {"username": name, "password": password},
        ensure_ascii=False,
    ).encode("utf-8")
    protected = _protect_bytes(payload)
    if protected is None:
        return False
    path = remember_login_path()
    tmp = path.with_suffix(".bin.tmp")
    try:
        tmp.write_bytes(protected)
        tmp.replace(path)
    except OSError:
        get_logger().exception("remember_login_write_failed")
        _remove_quietly(tmp)
        return False
    return True


def load_remembered_login() -> dict[str, str] | None:
    """读取已记住的用户名和密码；没有或无法解密时返回 None。"""
    path = remember_login_path()
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if not raw:
        return None
    plain = _unprotect_bytes(raw)
    if plain is None:
        return None
    parsed = _parse_credentials(plain)
    if parsed is None:
        clear_remembered_login()
        return None
    return parsed


def clear_remembered_login() -> None:
    """删除已记住的登录凭据。"""
    _remove_quietly(remember_login_path())
    _remove_quietly(remember_login_path().with_suffix(".bin.tmp"))


def remembered_login_payload() -> dict[str, Any]:
    """返回登录页填充用的公开结果；未记住时不含账号密码。"""
    loaded = load_remembered_login()
    if loaded is None:
        return {"remembered": False, "username": None, "password": None}
    return {
        "remembered": True,
        "username": loaded["username"],
        "password": loaded["password"],
    }


def apply_remember_choice(remember: bool, username: str, password: str) -> None:
    """登录成功后按勾选保存或清除记住的凭据。"""
    if remember:
        save_remembered_login(username, password)
        return
    clear_remembered_login()


def _parse_credentials(plain: bytes) -> dict[str, str] | None:
    try:
        payload = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    username = payload.get("username")
    password = payload.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return None
    name = username.strip()
    if not name or not password:
        return None
    if len(name) > USERNAME_MAX or len(password) > PASSWORD_MAX:
        return None
    return {"username": name, "password": password}


def _protect_bytes(data: bytes) -> bytes | None:
    if sys.platform != WINDOWS_PLATFORM:
        get_logger().error("remember_login_unsupported")
        return None
    return _crypt_protect(data, protect=True)


def _unprotect_bytes(data: bytes) -> bytes | None:
    if sys.platform != WINDOWS_PLATFORM:
        return None
    return _crypt_protect(data, protect=False)


def _crypt_protect(data: bytes, *, protect: bool) -> bytes | None:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = _DataBlob(
        len(data),
        ctypes.cast(in_buffer, ctypes.POINTER(ctypes.c_byte)),
    )
    blob_out = _DataBlob()
    action = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    flags = CRYPTPROTECT_UI_FORBIDDEN
    try:
        ok = action(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            flags,
            ctypes.byref(blob_out),
        )
    except (AttributeError, OSError, ValueError):
        get_logger().exception("remember_login_crypt_failed")
        return None
    if not ok:
        get_logger().error("remember_login_crypt_failed")
        return None
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel32.LocalFree(blob_out.pbData)


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        get_logger().exception("remember_login_clear_failed")
