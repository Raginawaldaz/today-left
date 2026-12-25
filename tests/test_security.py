"""安全加固：日志脱敏、KDF 升级、AAD 绑定与用户名隐藏。"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import sqlite3
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient

from app.core.accounts import DUMMY_HASH, DUMMY_SALT, authenticate
from app.core.crypto import (
    LEGACY_SCRYPT_N,
    SCRYPT_N,
    VAULT_MAGIC,
    VAULT_VERSION,
    VAULT_VERSION_LEGACY,
    CryptoError,
    decrypt_bytes,
    derive_wrap_key,
    encrypt_bytes,
    hash_password,
    kdf_params,
    scrypt_maxmem,
    unwrap_dek,
    wrap_associated_data,
    wrap_dek,
)
from app.core.db import LLM_LOG_KEEP, append_llm_log, init_schema, list_llm_logs
from app.core.logging_setup import LOG_BACKUP_COUNT, LOG_MAX_BYTES, redact_text, setup_logging
from app.core.paths import accounts_path, log_path, vault_path
from app.services import llm

PASSWORD = "password1"
LEGACY_KDF = {
    "name": "scrypt",
    "n": LEGACY_SCRYPT_N,
    "r": 8,
    "p": 1,
    "dklen": 32,
}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _register(client: TestClient, username: str, password: str = PASSWORD):
    return client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": password,
            "password_confirm": password,
        },
    )


def _legacy_scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=LEGACY_SCRYPT_N,
        r=8,
        p=1,
        dklen=32,
        maxmem=scrypt_maxmem(LEGACY_SCRYPT_N, 8),
    )


def _memory_snapshot() -> bytes:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_schema(conn)
    snapshot = conn.serialize()
    conn.close()
    return snapshot


def _encrypt_legacy_vault(dek: bytes, plaintext: bytes) -> bytes:
    nonce = b"\x11" * 12
    ciphertext = AESGCM(dek).encrypt(nonce, plaintext, None)
    return VAULT_MAGIC + bytes([VAULT_VERSION_LEGACY]) + nonce + ciphertext


def _write_legacy_account(
    data_dir: Path,
    username: str,
    password: str,
    *,
    vault_version: int = VAULT_VERSION_LEGACY,
) -> tuple[str, bytes]:
    account_id = "ab" * 16
    password_salt = b"\x01" * 16
    wrap_salt = b"\x02" * 16
    dek = b"\x03" * 32
    wrap_key = _legacy_scrypt(password, wrap_salt)
    nonce = b"\x04" * 12
    wrapped = nonce + AESGCM(wrap_key).encrypt(nonce, dek, None)
    store = {
        "version": 1,
        "accounts": [
            {
                "id": account_id,
                "username": username,
                "username_key": username.casefold(),
                "created_at": "2026-01-01T00:00:00",
                "password_salt": _b64(password_salt),
                "password_hash": _b64(_legacy_scrypt(password, password_salt)),
                "wrap_salt": _b64(wrap_salt),
                "wrapped_dek": _b64(wrapped),
                "kdf": LEGACY_KDF,
            }
        ],
    }
    (data_dir / "accounts.json").write_text(
        json.dumps(store, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    vaults = data_dir / "vaults"
    vaults.mkdir(parents=True, exist_ok=True)
    snapshot = _memory_snapshot()
    if vault_version == VAULT_VERSION_LEGACY:
        vault = _encrypt_legacy_vault(dek, snapshot)
    else:
        vault = encrypt_bytes(dek, snapshot, account_id)
    (vaults / f"{account_id}.bin").write_bytes(vault)
    return account_id, dek


def test_redact_text_keeps_python_traceback_tokens() -> None:
    sample = (
        'File "D:\\\\today-left\\\\app\\\\core\\\\crypto.py", line 12, in hash_password\n'
        "json.loads\n"
        "sqlite3.OperationalError\n"
        "app.core.main\n"
        "logging_setup.py"
    )
    redacted = redact_text(sample, debug=False)
    assert "crypto.py" in redacted
    assert "json.loads" in redacted
    assert "sqlite3.OperationalError" in redacted
    assert "app.core.main" in redacted
    assert "logging_setup.py" in redacted
    assert "[redacted-host]" not in redacted


def test_redact_text_still_hides_hosts_and_urls() -> None:
    sample = (
        "secret-llm.example.test "
        "https://api.openai.com/v1 "
        "localhost 127.0.0.1 openai.com dashscope.aliyuncs.com"
    )
    redacted = redact_text(sample, debug=False)
    assert "secret-llm.example.test" not in redacted
    assert "https://api.openai.com/v1" not in redacted
    assert "localhost" not in redacted
    assert "127.0.0.1" not in redacted
    assert "openai.com" not in redacted
    assert "dashscope.aliyuncs.com" not in redacted
    assert "[redacted-host]" in redacted
    assert "[redacted-url]" in redacted


def test_redact_text_debug_keeps_hosts() -> None:
    sample = (
        "host=secret-llm.example.test "
        "url=https://api.openai.com/v1 "
        "api_key=plain-secret "
        "sk-live-secret-key-xyz"
    )
    redacted = redact_text(sample, debug=True)
    assert "secret-llm.example.test" in redacted
    assert "https://api.openai.com/v1" in redacted
    assert "plain-secret" not in redacted
    assert "sk-live-secret-key-xyz" not in redacted
    assert "api_key=[redacted]" in redacted
    assert "[redacted-key]" in redacted


def test_outer_log_redacts_llm_secrets_and_skips_lifecycle(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_logging(debug=False)
    logging.getLogger("today_left").info("desktop window opening on port 1234")
    logging.getLogger("today_left").info("desktop window closed")
    secret_url = "https://secret-llm.example.test/v1"
    secret_key = "sk-live-secret-key-xyz"
    client.put(
        "/api/settings",
        json={
            "llm_base_url": secret_url,
            "llm_api_key": secret_key,
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )

    def boom(_messages):
        raise RuntimeError(
            f"connect failed {secret_url} host=secret-llm.example.test key={secret_key}"
        )

    class FakeHttpClient:
        def close(self) -> None:
            return None

    monkeypatch.setattr(
        llm,
        "_client",
        lambda: (
            object(),
            {
                "llm_base_url": secret_url,
                "llm_api_key": secret_key,
                "llm_model": "demo-model",
                "llm_supports_vision": False,
            },
            FakeHttpClient(),
        ),
    )
    monkeypatch.setattr(llm, "complete_json", llm.complete_json)

    class FakeCompletions:
        def create(self, **_kwargs):
            boom([])

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(
        llm,
        "_client",
        lambda: (
            FakeClient(),
            {
                "llm_base_url": secret_url,
                "llm_api_key": secret_key,
                "llm_model": "demo-model",
                "llm_supports_vision": False,
            },
            FakeHttpClient(),
        ),
    )
    response = client.post("/api/extract", json={"text": "整理今天的事"})
    assert response.status_code == 400
    text = log_path().read_text(encoding="utf-8") if log_path().exists() else ""
    assert "llm_request_failed" in text
    assert secret_url not in text
    assert "secret-llm.example.test" not in text
    assert secret_key not in text
    assert "desktop window opening" not in text
    assert "desktop window closed" not in text
    assert "整理今天的事" not in text


def test_outer_log_rotates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    setup_logging(debug=False)
    logger = logging.getLogger("today_left")
    chunk = "x" * 4096
    for _ in range(400):
        logger.error("rotate-check %s", chunk)
    log_file = log_path()
    backup = Path(str(log_file) + ".1")
    assert log_file.exists()
    assert log_file.stat().st_size <= LOG_MAX_BYTES + 8192
    assert backup.exists()
    extras = list(tmp_path.glob("today-left.log.*"))
    assert len(extras) <= LOG_BACKUP_COUNT


def test_setup_logging_skips_reconfigure_when_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    setup_logging(debug=False)
    handler = logging.getLogger().handlers[0]
    setup_logging()
    setup_logging(debug=False)
    assert logging.getLogger().handlers[0] is handler


def test_setup_logging_reconfigures_when_data_dir_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    monkeypatch.setenv("TODAY_LEFT_DATA", str(first_dir))
    setup_logging(debug=False)
    monkeypatch.setenv("TODAY_LEFT_DATA", str(second_dir))
    setup_logging(debug=False)
    logging.getLogger("today_left").error("path-switch")
    second_log = second_dir / "today-left.log"
    assert second_log.exists()
    assert "path-switch" in second_log.read_text(encoding="utf-8")


def test_inner_llm_logs_are_encrypted_and_capped(client: TestClient) -> None:
    settings = {
        "llm_base_url": "https://inner-llm.example.test/v1",
        "llm_model": "demo-model",
    }
    for index in range(LLM_LOG_KEEP + 5):
        append_llm_log(
            settings["llm_base_url"],
            settings["llm_model"],
            "ok",
            f"n={index}",
        )
    rows = list_llm_logs()
    assert len(rows) == LLM_LOG_KEEP
    store = json.loads(accounts_path().read_text(encoding="utf-8"))
    account_id = store["accounts"][0]["id"]
    vault = vault_path(account_id).read_bytes()
    assert b"inner-llm.example.test" not in vault
    assert b"llm_logs" not in vault
    log_text = log_path().read_text(encoding="utf-8") if log_path().exists() else ""
    assert "inner-llm.example.test" not in log_text


def test_scrypt_n_65536_and_legacy_upgrade(
    raw_client: TestClient, tmp_path: Path
) -> None:
    params = kdf_params()
    assert params["n"] == SCRYPT_N == 65536
    digest = hash_password("password1", b"\x05" * 16, params)
    assert len(digest) == 32

    _write_legacy_account(tmp_path, "alice", PASSWORD)
    login = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
    )
    assert login.status_code == 200
    store = json.loads(accounts_path().read_text(encoding="utf-8"))
    account = store["accounts"][0]
    assert account["kdf"]["n"] == 65536
    assert account["wrapped_dek_version"] == 2
    assert "username" not in account
    raw_client.post("/api/auth/logout")
    again = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
    )
    assert again.status_code == 200


def test_vault_aad_blocks_cross_account_and_header_tamper(
    raw_client: TestClient,
) -> None:
    assert _register(raw_client, "alice").status_code == 200
    raw_client.post("/api/tasks", json={"title": "alice-task"})
    raw_client.post("/api/auth/logout")
    assert _register(raw_client, "bob", "password2").status_code == 200
    raw_client.post("/api/auth/logout")

    store = json.loads(accounts_path().read_text(encoding="utf-8"))
    by_hash = {item["id"]: item for item in store["accounts"]}
    ids = list(by_hash)
    alice_id, bob_id = ids[0], ids[1]
    alice_vault = vault_path(alice_id).read_bytes()
    bob_vault = vault_path(bob_id).read_bytes()
    assert alice_vault[4] == VAULT_VERSION
    vault_path(bob_id).write_bytes(alice_vault)
    stolen = raw_client.post(
        "/api/auth/login",
        json={"username": "bob", "password": "password2"},
    )
    assert stolen.status_code == 400

    vault_path(bob_id).write_bytes(bob_vault)
    tampered = bytearray(bob_vault)
    tampered[4] = VAULT_VERSION_LEGACY
    vault_path(bob_id).write_bytes(bytes(tampered))
    broken = raw_client.post(
        "/api/auth/login",
        json={"username": "bob", "password": "password2"},
    )
    assert broken.status_code == 400

    dek = b"\x09" * 32
    packed = encrypt_bytes(dek, b"hello-vault", alice_id)
    with pytest.raises(CryptoError):
        decrypt_bytes(dek, packed, bob_id)
    header_tampered = bytearray(packed)
    header_tampered[0] = ord("X")
    with pytest.raises(CryptoError):
        decrypt_bytes(dek, bytes(header_tampered), alice_id)


def test_wrapped_dek_aad_and_legacy_vault_upgrade(
    raw_client: TestClient, tmp_path: Path
) -> None:
    wrap_key = b"\x0a" * 32
    dek = b"\x0b" * 32
    packed = wrap_dek(wrap_key, dek, wrap_associated_data("acct-a"))
    with pytest.raises(CryptoError):
        unwrap_dek(wrap_key, packed, wrap_associated_data("acct-b"))
    assert unwrap_dek(wrap_key, packed, wrap_associated_data("acct-a")) == dek

    account_id, legacy_dek = _write_legacy_account(tmp_path, "carol", PASSWORD)
    login = raw_client.post(
        "/api/auth/login",
        json={"username": "carol", "password": PASSWORD},
    )
    assert login.status_code == 200
    upgraded = vault_path(account_id).read_bytes()
    assert upgraded.startswith(VAULT_MAGIC + bytes([VAULT_VERSION]))
    snapshot = decrypt_bytes(legacy_dek, upgraded, account_id)
    assert snapshot
    store = json.loads(accounts_path().read_text(encoding="utf-8"))
    assert store["accounts"][0]["wrapped_dek_version"] == 2
    wrap_salt = base64.b64decode(store["accounts"][0]["wrap_salt"])
    wrapped = base64.b64decode(store["accounts"][0]["wrapped_dek"])
    new_wrap_key = derive_wrap_key(PASSWORD, wrap_salt, store["accounts"][0]["kdf"])
    with pytest.raises(CryptoError):
        unwrap_dek(new_wrap_key, wrapped, None)
    assert unwrap_dek(
        new_wrap_key, wrapped, wrap_associated_data(account_id)
    ) == legacy_dek


def test_accounts_hide_username_and_migrate_legacy(
    raw_client: TestClient, tmp_path: Path
) -> None:
    assert _register(raw_client, "Alice").status_code == 200
    text = accounts_path().read_text(encoding="utf-8")
    assert "Alice" not in text
    assert "alice" not in text
    raw_client.post("/api/auth/logout")
    again = _register(raw_client, "alice")
    assert again.status_code == 409

    raw_client.post("/api/auth/logout")
    _write_legacy_account(tmp_path, "dave", PASSWORD)
    status = raw_client.get("/api/auth/status")
    assert status.status_code == 200
    migrated = accounts_path().read_text(encoding="utf-8")
    assert "dave" not in migrated
    payload = json.loads(migrated)
    assert "username_salt" in payload
    assert "username_kdf" in payload
    assert "username" not in payload["accounts"][0]
    assert "username_hash" in payload["accounts"][0]
    login = raw_client.post(
        "/api/auth/login",
        json={"username": "dave", "password": PASSWORD},
    )
    assert login.status_code == 200
    assert login.json()["username"] == "dave"


def test_dummy_verify_uses_one_password_scrypt(
    raw_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _register(raw_client, "erin").status_code == 200
    raw_client.post("/api/auth/logout")

    calls: list[int] = []
    real_scrypt = hashlib.scrypt

    def spy_scrypt(*args, **kwargs):
        calls.append(int(kwargs["n"]))
        return real_scrypt(*args, **kwargs)

    monkeypatch.setattr("app.core.crypto.hashlib.scrypt", spy_scrypt)

    missing_calls_before = len(calls)
    missing = raw_client.post(
        "/api/auth/login",
        json={"username": "nobody", "password": "wrong-password"},
    )
    assert missing.status_code == 401
    missing_ns = calls[missing_calls_before:]
    assert missing_ns.count(SCRYPT_N) == 1

    wrong_before = len(calls)
    wrong = raw_client.post(
        "/api/auth/login",
        json={"username": "erin", "password": "wrong-password"},
    )
    assert wrong.status_code == 401
    wrong_ns = calls[wrong_before:]
    assert wrong_ns.count(SCRYPT_N) == 1
    assert len(missing_ns) == len(wrong_ns)

    dummy_before = len(calls)
    from app.core.accounts import _dummy_verify

    _dummy_verify("wrong-password")
    dummy_ns = calls[dummy_before:]
    assert dummy_ns == [SCRYPT_N]
    assert DUMMY_SALT
    assert DUMMY_HASH


def test_dummy_hash_is_static_32_bytes() -> None:
    assert DUMMY_HASH == bytes(32)
    assert len(DUMMY_HASH) == 32


def test_authenticate_legacy_direct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    _write_legacy_account(tmp_path, "erin", PASSWORD)
    account, dek = authenticate("erin", PASSWORD)
    assert dek == b"\x03" * 32
    assert "username" not in account
    store = json.loads((tmp_path / "accounts.json").read_text(encoding="utf-8"))
    assert store["accounts"][0]["kdf"]["n"] == 65536
