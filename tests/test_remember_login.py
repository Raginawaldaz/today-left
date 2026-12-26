"""记住登录凭据的加密保存与登录页填充接口。"""

from __future__ import annotations

import sys

import pytest

from app.core.desktop import DesktopApi
from app.core.paths import accounts_path, remember_login_path
from app.core.remember_login import (
    clear_remembered_login,
    load_remembered_login,
    save_remembered_login,
)

PASSWORD = "password1"


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="记住我使用 Windows DPAPI")


def test_save_and_load_remembered_login(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    assert save_remembered_login("alice", PASSWORD) is True
    loaded = load_remembered_login()
    assert loaded == {"username": "alice", "password": PASSWORD}
    raw = remember_login_path().read_bytes()
    assert PASSWORD.encode("utf-8") not in raw
    assert b"alice" not in raw


def test_clear_remembered_login(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    assert save_remembered_login("alice", PASSWORD) is True
    clear_remembered_login()
    assert load_remembered_login() is None
    assert not remember_login_path().exists()


def test_remembered_api_is_public_and_empty_by_default(raw_client) -> None:
    response = raw_client.get("/api/auth/remembered")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "remembered": False,
        "username": None,
    }
    assert "password" not in body


def test_login_remember_fills_next_time(raw_client) -> None:
    created = raw_client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        },
    )
    assert created.status_code == 200
    raw_client.post("/api/auth/logout")
    logged_in = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD, "remember": True},
    )
    assert logged_in.status_code == 200
    raw_client.post("/api/auth/logout")
    remembered = raw_client.get("/api/auth/remembered")
    assert remembered.status_code == 200
    body = remembered.json()
    assert body["remembered"] is True
    assert body["username"] == "alice"
    assert "password" not in body
    raw = remember_login_path().read_bytes()
    assert PASSWORD.encode("utf-8") not in raw
    accounts = accounts_path().read_text(encoding="utf-8")
    assert PASSWORD not in accounts


def test_login_without_remember_clears_saved_credentials(raw_client) -> None:
    created = raw_client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        },
    )
    assert created.status_code == 200
    raw_client.post("/api/auth/logout")
    remembered_login = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD, "remember": True},
    )
    assert remembered_login.status_code == 200
    raw_client.post("/api/auth/logout")
    plain_login = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD, "remember": False},
    )
    assert plain_login.status_code == 200
    raw_client.post("/api/auth/logout")
    remembered = raw_client.get("/api/auth/remembered")
    assert remembered.json()["remembered"] is False
    assert not remember_login_path().exists()


def test_failed_login_keeps_remembered_credentials(raw_client) -> None:
    created = raw_client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        },
    )
    assert created.status_code == 200
    raw_client.post("/api/auth/logout")
    assert raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD, "remember": True},
    ).status_code == 200
    raw_client.post("/api/auth/logout")
    failed = raw_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "wrong-password", "remember": False},
    )
    assert failed.status_code == 401
    remembered = raw_client.get("/api/auth/remembered").json()
    assert remembered["remembered"] is True
    assert remembered["username"] == "alice"
    assert "password" not in remembered


def test_desktop_api_reads_remembered_login(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    empty = DesktopApi().remembered_login()
    assert empty == {"remembered": False, "username": None, "password": None}
    assert save_remembered_login("alice", PASSWORD) is True
    loaded = DesktopApi().remembered_login()
    assert loaded == {
        "remembered": True,
        "username": "alice",
        "password": PASSWORD,
    }
