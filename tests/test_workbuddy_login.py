"""WorkBuddy 浏览器自动登录流程与任务运行器登录重试。"""

from __future__ import annotations

import time
from typing import Any

from app.agent import workbuddy_login
from app.agent.harness import (
    AgentHarness,
    HarnessInfo,
    HarnessLoginError,
    ProgressCallback,
    RunOptions,
)
from app.agent.job import (
    STATUS_CANCELLED,
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    cancel_job,
    job_snapshot,
    reset_job_runner_for_tests,
    start_job,
)
from app.agent.registry import set_harnesses_for_tests
from app.agent.workbuddy_login import (
    LOGIN_BROWSER_FAILED,
    LOGIN_CANCELLED_DETAIL,
    LOGIN_START_FAILED,
    LOGIN_TIMEOUT_DETAIL,
    LOGIN_URL_FAILED,
    WorkBuddyBrowserLogin,
)


class _FakeProc:
    def __init__(self, *, exits: bool = False) -> None:
        self.pid = 0
        self.returncode = 0 if exits else None
        self.killed = False
        self.exits = exits

    def poll(self) -> int | None:
        return 0 if (self.exits or self.killed) else None

    def kill(self) -> None:
        self.killed = True
        self.returncode = 0

    def wait(self, timeout: float | None = None) -> int:
        return 0


def _patch_login_env(
    monkeypatch,
    *,
    status_sequence: list[bool],
    auth_url: str = "https://example.test/login?state=abc",
    open_result: bool = True,
    popen_error: bool = False,
) -> dict[str, Any]:
    fake = _FakeProc()
    captured: dict[str, Any] = {
        "proc": fake,
        "opened": [],
        "urls": [],
        "popen_kwargs": None,
    }

    def fake_popen(**kwargs):
        captured["popen_kwargs"] = kwargs
        if popen_error:
            raise OSError("start failed")
        return fake

    statuses = list(status_sequence)

    def fake_request(url: str, **kwargs):
        captured["urls"].append((url, kwargs))
        if url.endswith("/api/v1/health"):
            return 200, {"data": {"status": "ok"}}
        if url.endswith("/api/v1/auth/account/login"):
            return 200, {"data": {"success": True, "authUrl": auth_url}}
        if url.endswith("/api/v1/auth/account/status"):
            authenticated = statuses.pop(0) if statuses else True
            return 200, {"data": {"authenticated": authenticated}}
        return 0, None

    def fake_open(url: str) -> bool:
        captured["opened"].append(url)
        return open_result

    monkeypatch.setattr(workbuddy_login.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(workbuddy_login, "_free_loopback_port", lambda: 54321)
    monkeypatch.setattr(workbuddy_login, "_request_json", fake_request)
    monkeypatch.setattr(workbuddy_login, "_open_browser", fake_open)
    return captured


def test_browser_login_succeeds_and_uses_local_server(monkeypatch) -> None:
    captured = _patch_login_env(
        monkeypatch, status_sequence=[False, False, True]
    )
    session = WorkBuddyBrowserLogin(
        ["codebuddy.exe"], None, timeout_s=1.0, poll_s=0.001, start_timeout_s=1.0
    )
    detail = session.run()
    assert detail == ""
    assert captured["opened"] == ["https://example.test/login?state=abc"]
    kwargs = captured["popen_kwargs"]
    assert kwargs["args"] == [
        "codebuddy.exe",
        "--serve",
        "--port",
        "54321",
        "--auth",
        "none",
    ]
    assert kwargs["shell"] is False
    assert "env" not in kwargs
    assert captured["proc"].killed is True
    for url, request_kwargs in captured["urls"]:
        assert url.startswith("http://127.0.0.1:54321/")
    login_requests = [
        kwargs
        for url, kwargs in captured["urls"]
        if url.endswith("/api/v1/auth/account/login")
    ]
    assert login_requests[0]["method"] == "POST"


def test_browser_login_timeout_kills_service(monkeypatch) -> None:
    captured = _patch_login_env(monkeypatch, status_sequence=[False] * 100)
    session = WorkBuddyBrowserLogin(
        ["codebuddy.exe"], None, timeout_s=0.03, poll_s=0.005, start_timeout_s=0.5
    )
    detail = session.run()
    assert detail == LOGIN_TIMEOUT_DETAIL
    assert captured["proc"].killed is True


def test_browser_login_start_failure(monkeypatch) -> None:
    _patch_login_env(monkeypatch, status_sequence=[], popen_error=True)
    session = WorkBuddyBrowserLogin(["codebuddy.exe"], None)
    assert session.run() == LOGIN_START_FAILED


def test_browser_login_missing_url(monkeypatch) -> None:
    captured = _patch_login_env(monkeypatch, status_sequence=[])
    captured["opened"].clear()

    def bad_request(url: str, **kwargs):
        if url.endswith("/api/v1/health"):
            return 200, {"data": {"status": "ok"}}
        return 200, {"data": {"success": True}}

    monkeypatch.setattr(workbuddy_login, "_request_json", bad_request)
    session = WorkBuddyBrowserLogin(["codebuddy.exe"], None)
    assert session.run() == LOGIN_URL_FAILED
    assert captured["proc"].killed is True


def test_browser_login_open_browser_failure(monkeypatch) -> None:
    captured = _patch_login_env(
        monkeypatch, status_sequence=[], open_result=False
    )
    session = WorkBuddyBrowserLogin(["codebuddy.exe"], None)
    assert session.run() == LOGIN_BROWSER_FAILED
    assert captured["proc"].killed is True


def test_browser_login_cancel_stops_service(monkeypatch) -> None:
    captured = _patch_login_env(monkeypatch, status_sequence=[False] * 100)
    session = WorkBuddyBrowserLogin(
        ["codebuddy.exe"], None, timeout_s=5.0, poll_s=0.05, start_timeout_s=1.0
    )
    original_request = workbuddy_login._request_json

    def cancelling_request(url: str, **kwargs):
        if url.endswith("/api/v1/auth/account/status"):
            session.cancel()
        return original_request(url, **kwargs)

    monkeypatch.setattr(workbuddy_login, "_request_json", cancelling_request)
    detail = session.run()
    assert detail == LOGIN_CANCELLED_DETAIL
    assert captured["proc"].killed is True


def test_browser_login_passes_desktop_env(monkeypatch) -> None:
    captured = _patch_login_env(monkeypatch, status_sequence=[True])
    env = {"ELECTRON_RUN_AS_NODE": "1", "CODEBUDDY_FORCE_LITE_WB_BUNDLE": "1"}
    session = WorkBuddyBrowserLogin(
        ["WorkBuddy-app.exe", "codebuddy"], env, poll_s=0.001
    )
    assert session.run() == ""
    assert captured["popen_kwargs"]["env"] is env


class _LoginHarness(AgentHarness):
    """第一次运行报未登录，登录后第二次成功。"""

    def __init__(
        self,
        *,
        login_error: str = "",
        login_calls: list[int] | None = None,
        login_blocks: bool = False,
    ) -> None:
        self.harness_id = "fake-login"
        self.display_name = "Fake Login"
        self.runs = 0
        self.login_calls = login_calls if login_calls is not None else []
        self.login_error = login_error
        self.login_blocks = login_blocks
        self.login_started = False

    def detect(self) -> HarnessInfo:
        return HarnessInfo(
            harness_id=self.harness_id,
            display_name=self.display_name,
            available=True,
            note="可用",
            install_hint="",
        )

    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
        options: RunOptions | None = None,
    ) -> str:
        self.runs += 1
        if self.runs == 1:
            raise HarnessLoginError("需要登录")
        return "登录后完成"

    def open_login(self) -> None:
        self.login_calls.append(self.runs)
        if self.login_error:
            raise HarnessLoginError(self.login_error)
        if self.login_blocks:
            self.login_started = True
            time.sleep(1.0)

    def cancel(self) -> None:
        return None


def _wait_job(timeout: float = 2.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = job_snapshot()
        if snap["status"] != STATUS_RUNNING:
            return snap
        time.sleep(0.01)
    raise AssertionError("任务未在时限内结束")


def test_job_opens_login_and_retries_after_success(tmp_path) -> None:
    set_harnesses_for_tests(None)
    reset_job_runner_for_tests()
    fake = _LoginHarness()
    set_harnesses_for_tests([fake])
    try:
        started = start_job("fake-login", "做事", str(tmp_path))
        assert started["ok"] is True
        snap = _wait_job()
        assert snap["status"] == STATUS_SUCCEEDED
        assert snap["result"] == "登录后完成"
        assert fake.runs == 2
        assert fake.login_calls == [1]
    finally:
        reset_job_runner_for_tests()
        set_harnesses_for_tests(None)


def test_job_login_failure_marks_task_failed(tmp_path) -> None:
    set_harnesses_for_tests(None)
    reset_job_runner_for_tests()
    fake = _LoginHarness(login_error="登录失败了")
    set_harnesses_for_tests([fake])
    try:
        start_job("fake-login", "做事", str(tmp_path))
        snap = _wait_job()
        assert snap["status"] == STATUS_FAILED
        assert "登录失败" in snap["detail"]
        assert fake.runs == 1
    finally:
        reset_job_runner_for_tests()
        set_harnesses_for_tests(None)


def test_job_cancel_during_login(tmp_path) -> None:
    set_harnesses_for_tests(None)
    reset_job_runner_for_tests()
    fake = _LoginHarness(login_blocks=True)
    set_harnesses_for_tests([fake])
    try:
        start_job("fake-login", "做事", str(tmp_path))
        deadline = time.time() + 2.0
        while not fake.login_started and time.time() < deadline:
            time.sleep(0.01)
        assert fake.login_started is True
        cancel_job()
        snap = _wait_job()
        assert snap["status"] == STATUS_CANCELLED
    finally:
        reset_job_runner_for_tests()
        set_harnesses_for_tests(None)
