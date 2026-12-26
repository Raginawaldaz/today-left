"""按账号保险库锁与账户表短锁。"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.core.accounts import init_store, load_store, register_account
from app.core.session import logout_session
from app.core.vault_lock import acquire_vault_lock, release_vault_lock

CHILD_HOLD_LOCK = """
import os
import sys
import time
from pathlib import Path

data_dir, account_id, ready_path = sys.argv[1], sys.argv[2], sys.argv[3]
os.environ["TODAY_LEFT_DATA"] = data_dir
from app.core.vault_lock import acquire_vault_lock

lock = acquire_vault_lock(account_id)
if lock is None:
    raise SystemExit(2)
Path(ready_path).write_text("ok", encoding="utf-8")
time.sleep(30)
"""
READY_WAIT_S = 8.0
READY_POLL_S = 0.05
PASSWORD = "password1"


@pytest.fixture
def data_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    logout_session()
    yield tmp_path
    logout_session()


def _wait_ready(path: Path) -> None:
    deadline = time.time() + READY_WAIT_S
    while time.time() < deadline:
        if path.is_file() and path.read_text(encoding="utf-8") == "ok":
            return
        time.sleep(READY_POLL_S)
    raise AssertionError("子进程未能持有保险库锁")


def _hold_lock_in_child(data_home: Path, account_id: str) -> subprocess.Popen[str]:
    ready = data_home / f"{account_id}.ready"
    env = os.environ.copy()
    env["TODAY_LEFT_DATA"] = str(data_home)
    proc = subprocess.Popen(
        [sys.executable, "-c", CHILD_HOLD_LOCK, str(data_home), account_id, str(ready)],
        cwd=str(Path(__file__).resolve().parent.parent),
        env=env,
    )
    try:
        _wait_ready(ready)
    except Exception:
        proc.kill()
        proc.wait(timeout=5)
        raise
    return proc


def test_same_account_second_acquire_in_process_reuses_lock(data_home):
    first = acquire_vault_lock("acct-a")
    second = acquire_vault_lock("acct-a")

    assert first is not None
    assert second is first
    release_vault_lock(first)


def test_different_accounts_can_lock_together(data_home):
    first = acquire_vault_lock("acct-a")
    second = acquire_vault_lock("acct-b")

    assert first is not None
    assert second is not None
    assert first is not second
    release_vault_lock(first)
    release_vault_lock(second)


def test_release_allows_same_account_to_lock_again(data_home):
    first = acquire_vault_lock("acct-a")
    assert first is not None
    release_vault_lock(first)

    again = acquire_vault_lock("acct-a")
    assert again is not None
    release_vault_lock(again)


def test_switching_account_releases_previous_lock(data_home):
    first = acquire_vault_lock("acct-a")
    second = acquire_vault_lock("acct-b")
    assert first is not None
    assert second is not None

    release_vault_lock(first)
    again = acquire_vault_lock("acct-a")
    assert again is not None
    release_vault_lock(again)
    release_vault_lock(second)


@pytest.mark.skipif(sys.platform != "win32", reason="跨进程命名锁按 Windows 互斥锁验证")
def test_other_process_blocks_same_account(data_home):
    holder = _hold_lock_in_child(data_home, "acct-a")
    try:
        assert acquire_vault_lock("acct-a") is None
        other = acquire_vault_lock("acct-b")
        assert other is not None
        release_vault_lock(other)
    finally:
        holder.kill()
        holder.wait(timeout=5)

    regained = acquire_vault_lock("acct-a")
    assert regained is not None
    release_vault_lock(regained)


def test_concurrent_register_keeps_both_accounts(data_home):
    init_store()
    errors: list[BaseException] = []

    def worker(name: str) -> None:
        try:
            register_account(name, PASSWORD)
        except BaseException as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=worker, args=("alice",)),
        threading.Thread(target=worker, args=("bob",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    hashes = load_store()["accounts"]
    assert len(hashes) == 2
