"""保险库写盘失败时回滚内存库、清理临时文件，并对调用方表现为失败。"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from app.core import db
from app.core.paths import vault_path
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
