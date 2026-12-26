from __future__ import annotations

import json
import sqlite3

import pytest

from app.core.crypto import CryptoError, decrypt_bytes
from app.core.paths import accounts_path, vault_path

PASSWORD = "password1"
OTHER_PASSWORD = "password2"


def _register(client, username: str, password: str = PASSWORD):
    return client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": password,
            "password_confirm": password,
        },
    )


def test_business_api_requires_login(raw_client):
    today = raw_client.get("/api/today")
    settings = raw_client.get("/api/settings")
    assert today.status_code == 401
    assert settings.status_code == 401


def test_register_opens_empty_board(raw_client):
    created = _register(raw_client, "alice")
    assert created.status_code == 200
    body = created.json()
    assert body["logged_in"] is True
    assert body["username"] == "alice"
    board = raw_client.get("/api/today")
    assert board.status_code == 200
    assert board.json()["remaining"] == 0


def test_duplicate_username_is_case_insensitive(raw_client):
    assert _register(raw_client, "Alice").status_code == 200
    raw_client.post("/api/auth/logout")
    again = _register(raw_client, "alice")
    assert again.status_code == 409


def test_login_rejected_when_vault_locked_elsewhere(
    raw_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _register(raw_client, "alice").status_code == 200
    raw_client.post("/api/auth/logout")
    monkeypatch.setattr("app.routers.auth.acquire_vault_lock", lambda _account_id: None)
    blocked = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "该账户已在其他窗口打开"
    assert raw_client.get("/api/today").status_code == 401


def test_wrong_password_rejected(raw_client):
    assert _register(raw_client, "alice").status_code == 200
    raw_client.post("/api/auth/logout")
    failed = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "wrong-password"},
    )
    assert failed.status_code == 401
    assert failed.json()["detail"] == "用户名或密码不正确"
    assert raw_client.get("/api/today").status_code == 401


def test_logout_blocks_data_access(client):
    created = client.post("/api/tasks", json={"title": "退出后不可见"})
    assert created.status_code == 201
    logged_out = client.post("/api/auth/logout")
    assert logged_out.status_code == 200
    assert logged_out.json()["logged_in"] is False
    assert client.get("/api/today").status_code == 401
    assert client.get("/api/tasks").status_code == 401


def test_accounts_are_isolated(raw_client):
    assert _register(raw_client, "alice").status_code == 200
    task = raw_client.post("/api/tasks", json={"title": "只属于 Alice"})
    assert task.status_code == 201
    raw_client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "alice-secret",
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )
    raw_client.post("/api/auth/logout")

    assert _register(raw_client, "bob", OTHER_PASSWORD).status_code == 200
    titles = [item["title"] for item in raw_client.get("/api/tasks").json()]
    assert titles == []
    settings = raw_client.get("/api/settings").json()
    assert settings["llm_configured"] is False
    assert settings["llm_key_set"] is False

    raw_client.post("/api/auth/logout")
    login = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
    )
    assert login.status_code == 200
    titles = [item["title"] for item in raw_client.get("/api/tasks").json()]
    assert titles == ["只属于 Alice"]
    alice_settings = raw_client.get("/api/settings").json()
    assert alice_settings["llm_configured"] is True
    assert alice_settings["llm_key_set"] is True


def test_accounts_file_hides_password(raw_client):
    assert _register(raw_client, "alice").status_code == 200
    text = accounts_path().read_text(encoding="utf-8")
    assert PASSWORD not in text
    assert "password_hash" in text
    assert "wrapped_dek" in text
    assert "alice" not in text
    payload = json.loads(text)
    assert "username" not in payload["accounts"][0]
    assert "username_hash" in payload["accounts"][0]
    assert "username_salt" in payload


def test_vault_hides_task_title(raw_client):
    assert _register(raw_client, "alice").status_code == 200
    marker = "独特标题XYZ-vault-check"
    created = raw_client.post("/api/tasks", json={"title": marker})
    assert created.status_code == 201
    store = accounts_path().read_text(encoding="utf-8")
    assert marker not in store
    account_id = json.loads(store)["accounts"][0]["id"]
    vault = vault_path(account_id).read_bytes()
    assert marker.encode("utf-8") not in vault
    assert b"alice-secret" not in vault


def test_wrong_password_cannot_open_vault(raw_client):
    assert _register(raw_client, "alice").status_code == 200
    account_id = json.loads(accounts_path().read_text(encoding="utf-8"))["accounts"][0]["id"]
    vault = vault_path(account_id).read_bytes()
    with pytest.raises(CryptoError):
        decrypt_bytes(b"0" * 32, vault, account_id)


def test_login_keeps_registered_username_casing(raw_client):
    created = _register(raw_client, "Reynolds")
    assert created.status_code == 200
    assert created.json()["username"] == "Reynolds"
    raw_client.post("/api/auth/logout")
    login = raw_client.post(
        "/api/auth/login",
        json={"username": "reynolds", "password": PASSWORD},
    )
    assert login.status_code == 200
    assert login.json()["username"] == "Reynolds"
    status = raw_client.get("/api/auth/status")
    assert status.status_code == 200
    assert status.json()["username"] == "Reynolds"


def _count_persist_session(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    from app.core import db

    calls: list[int] = []
    real_persist = db.persist_session

    def spy_persist(session: object) -> None:
        calls.append(1)
        real_persist(session)

    monkeypatch.setattr(db, "persist_session", spy_persist)
    return calls


def test_login_does_not_rewrite_existing_username(
    raw_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _register(raw_client, "alice").status_code == 200
    raw_client.post("/api/auth/logout")
    calls = _count_persist_session(monkeypatch)
    login = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
    )
    assert login.status_code == 200
    assert calls == []


def test_register_persists_vault_once(
    raw_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_persist_session(monkeypatch)
    created = _register(raw_client, "alice")
    assert created.status_code == 200
    assert calls == [1]
    account_id = json.loads(accounts_path().read_text(encoding="utf-8"))["accounts"][0][
        "id"
    ]
    assert vault_path(account_id).exists()


def test_register_rolls_back_when_vault_lock_fails(
    raw_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.routers import auth as auth_router

    original_acquire = auth_router.acquire_vault_lock
    monkeypatch.setattr(auth_router, "acquire_vault_lock", lambda _account_id: None)
    blocked = _register(raw_client, "alice")
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "该账户已在其他窗口打开"
    store = json.loads(accounts_path().read_text(encoding="utf-8"))
    assert store["accounts"] == []
    assert raw_client.get("/api/today").status_code == 401

    monkeypatch.setattr(auth_router, "acquire_vault_lock", original_acquire)
    created = _register(raw_client, "alice")
    assert created.status_code == 200
    assert created.json()["logged_in"] is True


def test_begin_session_logs_out_when_username_save_fails(
    raw_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _register(raw_client, "alice").status_code == 200
    raw_client.post("/api/auth/logout")

    def empty_username() -> str:
        return ""

    def boom(_username: str) -> None:
        raise sqlite3.Error("boom")

    monkeypatch.setattr("app.core.db.load_account_username", empty_username)
    monkeypatch.setattr("app.core.db.save_account_username", boom)
    with pytest.raises(sqlite3.Error):
        raw_client.post(
            "/api/auth/login",
            json={"username": "alice", "password": PASSWORD},
        )
    assert raw_client.get("/api/today").status_code == 401
    status = raw_client.get("/api/auth/status")
    assert status.status_code == 200
    assert status.json()["logged_in"] is False
