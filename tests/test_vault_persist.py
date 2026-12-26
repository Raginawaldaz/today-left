"""保险库写盘失败时回滚内存库、清理临时文件，并对调用方表现为失败。"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

import pytest

from app.core import db
from app.core.paths import accounts_path, vault_path
from app.core.session import is_logged_in, logout_session, require_session


def _fail_replace(tmp: Path, path: Path) -> None:
    raise OSError("vault replace failed")


def test_persist_failure_restores_last_vault_and_clears_tmp(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = client.post("/api/tasks", json={"title": "已保存"})
    assert created.status_code == 201
    session = require_session()
    vault = vault_path(session.account_id)
    vault_before = vault.read_bytes()
    tmp = vault.with_suffix(".bin.tmp")

    monkeypatch.setattr(db, "_replace_with_retry", _fail_replace)
    with pytest.raises(OSError, match="vault replace failed"):
        client.post("/api/tasks", json={"title": "不该留下"})

    titles = [item["title"] for item in client.get("/api/tasks").json()]
    assert "已保存" in titles
    assert "不该留下" not in titles
    assert vault.read_bytes() == vault_before
    assert not tmp.exists()


def test_persist_session_removes_tmp_when_replace_fails(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = require_session()
    tmp = vault_path(session.account_id).with_suffix(".bin.tmp")
    monkeypatch.setattr(db, "_replace_with_retry", _fail_replace)
    with pytest.raises(OSError, match="vault replace failed"):
        db.persist_session(session)
    assert not tmp.exists()


def test_logout_logs_when_persist_fails(
    client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    created = client.post("/api/tasks", json={"title": "退出前仍在内存"})
    assert created.status_code == 201

    def boom(_session: object) -> None:
        raise OSError("vault persist failed")

    monkeypatch.setattr(db, "persist_session", boom)
    with caplog.at_level(logging.ERROR):
        logout_session()
    assert is_logged_in() is False
    assert "vault_persist_on_close_failed" in caplog.text
    assert client.get("/api/today").status_code == 401


def test_first_persist_failure_rolls_back_without_vault(
    raw_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_replace = db._replace_with_retry
    monkeypatch.setattr(db, "_replace_with_retry", _fail_replace)
    with pytest.raises(OSError, match="vault replace failed"):
        raw_client.post(
            "/api/auth/register",
            json={
                "username": "alice",
                "password": "password1",
                "password_confirm": "password1",
            },
        )
    assert is_logged_in() is False
    assert raw_client.get("/api/today").status_code == 401
    store = json.loads(accounts_path().read_text(encoding="utf-8"))
    assert store["accounts"] == []

    monkeypatch.setattr(db, "_replace_with_retry", original_replace)
    created = raw_client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "password": "password1",
            "password_confirm": "password1",
        },
    )
    assert created.status_code == 200
    account_id = json.loads(accounts_path().read_text(encoding="utf-8"))["accounts"][0][
        "id"
    ]
    assert vault_path(account_id).exists()


def test_persist_failure_falls_back_to_memory_snapshot_when_disk_restore_fails(
    client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    created = client.post("/api/tasks", json={"title": "已保存"})
    assert created.status_code == 201

    def fail_restore(_session: object) -> None:
        raise OSError("vault unreadable")

    monkeypatch.setattr(db, "_replace_with_retry", _fail_replace)
    monkeypatch.setattr(db, "_restore_session_from_vault", fail_restore)
    with caplog.at_level(logging.ERROR):
        with pytest.raises(OSError, match="vault replace failed"):
            client.post("/api/tasks", json={"title": "不该留下"})

    titles = [item["title"] for item in client.get("/api/tasks").json()]
    assert "已保存" in titles
    assert "不该留下" not in titles
    assert "vault_restore_after_persist_failed" in caplog.text


def test_persist_failure_logs_out_when_both_restores_fail(
    client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    created = client.post("/api/tasks", json={"title": "已保存"})
    assert created.status_code == 201
    session = require_session()
    vault = vault_path(session.account_id)
    vault_before = vault.read_bytes()
    persist_calls: list[int] = []
    real_persist = db.persist_session

    def spy_persist(current: object) -> None:
        persist_calls.append(1)
        real_persist(current)

    def fail_restore(_session: object) -> None:
        raise OSError("vault unreadable")

    def fail_snapshot(_conn: object, _snapshot: bytes) -> None:
        raise sqlite3.Error("memory restore failed")

    monkeypatch.setattr(db, "persist_session", spy_persist)
    monkeypatch.setattr(db, "_replace_with_retry", _fail_replace)
    monkeypatch.setattr(db, "_restore_session_from_vault", fail_restore)
    monkeypatch.setattr(db, "_apply_memory_snapshot", fail_snapshot)
    with caplog.at_level(logging.ERROR):
        with pytest.raises(OSError, match="vault replace failed"):
            client.post("/api/tasks", json={"title": "不该留下"})

    assert is_logged_in() is False
    assert client.get("/api/today").status_code == 401
    assert persist_calls == [1]
    assert vault.read_bytes() == vault_before
    assert "vault_restore_after_persist_failed" in caplog.text
    assert "vault_snapshot_restore_failed" in caplog.text


def test_startup_removes_leftover_vault_tmp(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    vaults = tmp_path / "vaults"
    vaults.mkdir()
    leftover = vaults / "deadbeef.bin.tmp"
    leftover.write_bytes(b"cipher-tmp")
    kept = vaults / "deadbeef.bin"
    kept.write_bytes(b"cipher-vault")

    from app.core.main import create_app

    create_app()
    assert not leftover.exists()
    assert kept.read_bytes() == b"cipher-vault"


def test_tmp_cleanup_logs_when_unlink_keeps_failing(
    client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = require_session()
    real_unlink = Path.unlink

    def busy_unlink(self: Path, missing_ok: bool = False) -> None:
        if self.suffix == ".tmp" or self.name.endswith(".bin.tmp"):
            raise OSError("tmp busy")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(db, "_replace_with_retry", _fail_replace)
    monkeypatch.setattr(Path, "unlink", busy_unlink)
    monkeypatch.setattr(db.time, "sleep", lambda _seconds: None)
    with caplog.at_level(logging.ERROR):
        with pytest.raises(OSError, match="vault replace failed"):
            db.persist_session(session)
    assert "vault_tmp_cleanup_failed" in caplog.text
