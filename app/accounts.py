"""本机账户表：注册、查找与数据密钥取回。"""

from __future__ import annotations

import base64
import json
import secrets
from datetime import datetime
from typing import Any

from app.crypto import (
    CryptoError,
    derive_wrap_key,
    hash_password,
    kdf_params,
    new_dek,
    new_salt,
    unwrap_dek,
    verify_password,
    wrap_dek,
)
from app.paths import accounts_path, vaults_dir

ACCOUNTS_VERSION = 1
USERNAME_MIN = 1
USERNAME_MAX = 32
PASSWORD_MIN = 8
PASSWORD_MAX = 128
DUMMY_SALT = b"today-left-dummy"
DUMMY_HASH_PASSWORD = "today-left-dummy-password"


class AccountError(Exception):
    """账户校验或读写失败。"""


def normalize_username(username: str) -> str:
    return username.strip()


def username_key(username: str) -> str:
    return normalize_username(username).casefold()


def validate_username(username: str) -> str:
    name = normalize_username(username)
    if not (USERNAME_MIN <= len(name) <= USERNAME_MAX):
        raise AccountError("用户名长度须为 1 到 32 个字符")
    return name


def validate_password(password: str) -> str:
    if not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        raise AccountError("密码长度须为 8 到 128 个字符")
    return password


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def init_store() -> None:
    vaults_dir()
    path = accounts_path()
    if not path.exists():
        _write_store({"version": ACCOUNTS_VERSION, "accounts": []})


def _empty_store() -> dict[str, Any]:
    return {"version": ACCOUNTS_VERSION, "accounts": []}


def load_store() -> dict[str, Any]:
    path = accounts_path()
    if not path.exists():
        return _empty_store()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AccountError("账户表损坏，无法读取") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("accounts"), list):
        raise AccountError("账户表损坏，无法读取")
    return raw


def _write_store(store: dict[str, Any]) -> None:
    path = accounts_path()
    tmp = path.with_suffix(".json.tmp")
    payload = json.dumps(store, ensure_ascii=False, indent=2)
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def has_accounts() -> bool:
    return bool(load_store()["accounts"])


def find_account(username: str) -> dict[str, Any] | None:
    key = username_key(username)
    for item in load_store()["accounts"]:
        if item.get("username_key") == key:
            return item
    return None


def find_account_by_id(account_id: str) -> dict[str, Any] | None:
    for item in load_store()["accounts"]:
        if item.get("id") == account_id:
            return item
    return None


def _dummy_verify(password: str) -> None:
    verify_password(password, DUMMY_SALT, hash_password(DUMMY_HASH_PASSWORD, DUMMY_SALT))


def register_account(username: str, password: str) -> tuple[dict[str, Any], bytes]:
    name = validate_username(username)
    secret = validate_password(password)
    store = load_store()
    key = username_key(name)
    if any(item.get("username_key") == key for item in store["accounts"]):
        raise AccountError("用户名已存在")

    params = kdf_params()
    password_salt = new_salt()
    wrap_salt = new_salt()
    dek = new_dek()
    wrap_key = derive_wrap_key(secret, wrap_salt, params)
    account = {
        "id": secrets.token_hex(16),
        "username": name,
        "username_key": key,
        "created_at": _now_iso(),
        "password_salt": _b64(password_salt),
        "password_hash": _b64(hash_password(secret, password_salt, params)),
        "wrap_salt": _b64(wrap_salt),
        "wrapped_dek": _b64(wrap_dek(wrap_key, dek)),
        "kdf": params,
    }
    store["accounts"].append(account)
    _write_store(store)
    return account, dek


def authenticate(username: str, password: str) -> tuple[dict[str, Any], bytes]:
    account = find_account(username)
    if account is None:
        _dummy_verify(password)
        raise AccountError("用户名或密码不正确")

    params = account.get("kdf") if isinstance(account.get("kdf"), dict) else kdf_params()
    salt = _unb64(str(account["password_salt"]))
    expected = _unb64(str(account["password_hash"]))
    if not verify_password(password, salt, expected, params):
        raise AccountError("用户名或密码不正确")

    wrap_salt = _unb64(str(account["wrap_salt"]))
    wrapped = _unb64(str(account["wrapped_dek"]))
    wrap_key = derive_wrap_key(password, wrap_salt, params)
    try:
        dek = unwrap_dek(wrap_key, wrapped)
    except CryptoError as exc:
        raise AccountError("无法打开该账户的数据") from exc
    return account, dek
