"""本机账户表：注册、查找与数据密钥取回。"""

from __future__ import annotations

import base64
import hmac
import json
import secrets
from datetime import datetime
from typing import Any

from app.core.crypto import (
    SCRYPT_DKLEN,
    SCRYPT_N,
    WRAP_DEK_VERSION,
    WRAP_DEK_VERSION_LEGACY,
    CryptoError,
    derive_wrap_key,
    hash_password,
    hash_username,
    kdf_params,
    new_dek,
    new_salt,
    unwrap_dek,
    username_kdf_params,
    verify_password,
    wrap_associated_data,
    wrap_dek,
)
from app.core.logging_setup import get_logger
from app.core.paths import accounts_path, vault_path, vaults_dir
from app.core.vault_lock import store_write_lock

ACCOUNTS_VERSION = 2
USERNAME_MIN = 1
USERNAME_MAX = 32
PASSWORD_MIN = 8
PASSWORD_MAX = 128
DUMMY_SALT = b"today-left-dummy"
DUMMY_HASH = bytes(SCRYPT_DKLEN)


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
    with store_write_lock():
        path = accounts_path()
        if not path.exists():
            _write_store(_empty_store())
            return
        _load_store_unlocked()


def _empty_store() -> dict[str, Any]:
    store: dict[str, Any] = {"version": ACCOUNTS_VERSION, "accounts": []}
    _ensure_username_kdf(store)
    return store


def _ensure_username_kdf(store: dict[str, Any]) -> bool:
    changed = False
    if not store.get("username_salt"):
        store["username_salt"] = _b64(new_salt())
        changed = True
    if not isinstance(store.get("username_kdf"), dict):
        store["username_kdf"] = username_kdf_params()
        changed = True
    if store.get("version") != ACCOUNTS_VERSION:
        store["version"] = ACCOUNTS_VERSION
        changed = True
    return changed


def _username_params(store: dict[str, Any]) -> dict[str, int | str]:
    params = store.get("username_kdf")
    if isinstance(params, dict):
        return params
    return username_kdf_params()


def _account_username_hash(store: dict[str, Any], username: str) -> bytes:
    salt = _unb64(str(store["username_salt"]))
    return hash_username(username_key(username), salt, _username_params(store))


def _migrate_legacy_usernames(store: dict[str, Any]) -> bool:
    changed = False
    salt_ready = bool(store.get("username_salt"))
    for item in store["accounts"]:
        if not isinstance(item, dict):
            continue
        legacy_name = item.get("username") or item.get("username_key")
        if legacy_name and not item.get("username_hash"):
            if not salt_ready:
                _ensure_username_kdf(store)
                salt_ready = True
            item["username_hash"] = _b64(_account_username_hash(store, str(legacy_name)))
            changed = True
        if "username" in item:
            del item["username"]
            changed = True
        if "username_key" in item:
            del item["username_key"]
            changed = True
    return changed


def _migrate_store(store: dict[str, Any]) -> bool:
    changed = _ensure_username_kdf(store)
    if _migrate_legacy_usernames(store):
        changed = True
    return changed


def _read_store() -> dict[str, Any]:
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


def load_store() -> dict[str, Any]:
    with store_write_lock():
        return _load_store_unlocked()


def _load_store_unlocked() -> dict[str, Any]:
    store = _read_store()
    if _migrate_store(store):
        _write_store(store)
    return store


def _write_store(store: dict[str, Any]) -> None:
    path = accounts_path()
    tmp = path.with_suffix(".json.tmp")
    payload = json.dumps(store, ensure_ascii=False, indent=2)
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def has_accounts() -> bool:
    with store_write_lock():
        return bool(_load_store_unlocked()["accounts"])


def _hashes_equal(left: bytes, right: bytes) -> bool:
    if len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)


def find_account(username: str) -> dict[str, Any] | None:
    with store_write_lock():
        store = _load_store_unlocked()
        expected = _account_username_hash(store, username)
        matched: dict[str, Any] | None = None
        for item in store["accounts"]:
            stored = item.get("username_hash")
            if not stored:
                continue
            try:
                actual = _unb64(str(stored))
            except (ValueError, TypeError):
                continue
            if _hashes_equal(actual, expected):
                matched = item
        return matched


def find_account_by_id(account_id: str) -> dict[str, Any] | None:
    with store_write_lock():
        for item in _load_store_unlocked()["accounts"]:
            if item.get("id") == account_id:
                return item
    return None


def _dummy_verify(password: str) -> None:
    verify_password(password, DUMMY_SALT, DUMMY_HASH)


def _account_kdf(account: dict[str, Any]) -> dict[str, int | str]:
    params = account.get("kdf")
    if isinstance(params, dict):
        return params
    return kdf_params()


def _wrap_version(account: dict[str, Any]) -> int:
    raw = account.get("wrapped_dek_version")
    if raw is None:
        return WRAP_DEK_VERSION_LEGACY
    try:
        return int(raw)
    except (TypeError, ValueError):
        return WRAP_DEK_VERSION_LEGACY


def _wrap_aad_for(account: dict[str, Any]) -> bytes | None:
    if _wrap_version(account) == WRAP_DEK_VERSION_LEGACY:
        return None
    return wrap_associated_data(str(account["id"]), _wrap_version(account))


def _needs_secret_upgrade(account: dict[str, Any]) -> bool:
    params = _account_kdf(account)
    if int(params.get("n") or 0) != SCRYPT_N:
        return True
    if _wrap_version(account) != WRAP_DEK_VERSION:
        return True
    return False


def _upgrade_account_secrets(
    store: dict[str, Any],
    account: dict[str, Any],
    password: str,
    dek: bytes,
) -> None:
    params = kdf_params()
    password_salt = _unb64(str(account["password_salt"]))
    wrap_salt = _unb64(str(account["wrap_salt"]))
    wrap_key = derive_wrap_key(password, wrap_salt, params)
    account_id = str(account["id"])
    account["password_hash"] = _b64(hash_password(password, password_salt, params))
    account["wrapped_dek"] = _b64(
        wrap_dek(wrap_key, dek, wrap_associated_data(account_id))
    )
    account["kdf"] = params
    account["wrapped_dek_version"] = WRAP_DEK_VERSION
    for index, item in enumerate(store["accounts"]):
        if item.get("id") == account_id:
            store["accounts"][index] = account
            break
    _write_store(store)


def register_account(username: str, password: str) -> tuple[dict[str, Any], bytes]:
    name = validate_username(username)
    secret = validate_password(password)
    with store_write_lock():
        store = _load_store_unlocked()
        name_hash = _account_username_hash(store, name)
        for item in store["accounts"]:
            stored = item.get("username_hash")
            if stored and _hashes_equal(_unb64(str(stored)), name_hash):
                raise AccountError("用户名已存在")

        params = kdf_params()
        password_salt = new_salt()
        wrap_salt = new_salt()
        dek = new_dek()
        wrap_key = derive_wrap_key(secret, wrap_salt, params)
        account_id = secrets.token_hex(16)
        account = {
            "id": account_id,
            "username_hash": _b64(name_hash),
            "created_at": _now_iso(),
            "password_salt": _b64(password_salt),
            "password_hash": _b64(hash_password(secret, password_salt, params)),
            "wrap_salt": _b64(wrap_salt),
            "wrapped_dek": _b64(wrap_dek(wrap_key, dek, wrap_associated_data(account_id))),
            "wrapped_dek_version": WRAP_DEK_VERSION,
            "kdf": params,
        }
        store["accounts"].append(account)
        _write_store(store)
        return account, dek


def discard_unfinished_registration(account_id: str) -> None:
    """注册未完成时去掉刚写入的账户行，并清掉可能留下的保险库文件。"""
    key = str(account_id or "").strip()
    if not key:
        return
    with store_write_lock():
        store = _load_store_unlocked()
        kept = [item for item in store["accounts"] if item.get("id") != key]
        if len(kept) != len(store["accounts"]):
            store["accounts"] = kept
            _write_store(store)
    _remove_unfinished_vault_files(key)


def _remove_unfinished_vault_files(account_id: str) -> None:
    path = vault_path(account_id)
    for candidate in (path, path.with_suffix(".bin.tmp")):
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            get_logger().exception("unfinished_vault_cleanup_failed")


def authenticate(username: str, password: str) -> tuple[dict[str, Any], bytes]:
    with store_write_lock():
        store = _load_store_unlocked()
        expected_username = _account_username_hash(store, username)
        account: dict[str, Any] | None = None
        for item in store["accounts"]:
            stored = item.get("username_hash")
            if not stored:
                continue
            try:
                actual = _unb64(str(stored))
            except (ValueError, TypeError):
                continue
            if _hashes_equal(actual, expected_username):
                account = item

        if account is None:
            _dummy_verify(password)
            raise AccountError("用户名或密码不正确")

        params = _account_kdf(account)
        salt = _unb64(str(account["password_salt"]))
        expected = _unb64(str(account["password_hash"]))
        if not verify_password(password, salt, expected, params):
            raise AccountError("用户名或密码不正确")

        wrap_salt = _unb64(str(account["wrap_salt"]))
        wrapped = _unb64(str(account["wrapped_dek"]))
        wrap_key = derive_wrap_key(password, wrap_salt, params)
        try:
            dek = unwrap_dek(wrap_key, wrapped, _wrap_aad_for(account))
        except CryptoError as exc:
            raise AccountError("无法打开该账户的数据") from exc
        if _needs_secret_upgrade(account):
            _upgrade_account_secrets(store, account, password, dek)
        return account, dek
