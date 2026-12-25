"""用 WorkBuddy/CodeBuddy CLI 自带的本地服务完成浏览器 OAuth 登录。

只负责启动一次临时本地服务、取登录地址并用系统默认浏览器打开，然后轮询
认证状态。不读取、不记录响应中的账号信息或 token。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from typing import Any

from app.agent.cli_harness import CREATE_NO_WINDOW, stop_process

WINDOWS_PLATFORM = "win32"
REQUEST_HEADER = "x-codebuddy-request"
LOGIN_TIMEOUT_S = 180.0
START_TIMEOUT_S = 20.0
POLL_INTERVAL_S = 1.0
HEALTH_POLL_S = 0.3
REQUEST_TIMEOUT_S = 1.5
POST_LOGIN_TIMEOUT_S = 5.0
LOGIN_SUCCESS_SETTLE_S = 0.4
LOGIN_START_FAILED = "无法启动 WorkBuddy 登录服务，请重试"
LOGIN_URL_FAILED = "无法获取 WorkBuddy 登录地址，请重试"
LOGIN_BROWSER_FAILED = "无法打开浏览器，请检查默认浏览器设置后重试"
LOGIN_TIMEOUT_DETAIL = "WorkBuddy 登录超时，请重试"
LOGIN_CANCELLED_DETAIL = "已取消"
LOGIN_FAILED = "WorkBuddy 登录未完成，请重试"


class WorkBuddyBrowserLogin:
    """一次性的本地登录会话，可被任务取消中断。"""

    def __init__(
        self,
        command: list[str],
        env: dict[str, str] | None,
        *,
        timeout_s: float = LOGIN_TIMEOUT_S,
        start_timeout_s: float = START_TIMEOUT_S,
        poll_s: float = POLL_INTERVAL_S,
    ) -> None:
        self._command = command
        self._env = env
        self._timeout_s = float(timeout_s)
        self._start_timeout_s = float(start_timeout_s)
        self._poll_s = float(poll_s)
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[Any] | None = None
        self._port = 0

    def cancel(self) -> None:
        """请求停止登录流程并结束临时服务进程。"""
        self._cancel.set()
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            stop_process(proc)

    def run(self) -> str:
        """执行登录；成功返回空串，失败返回可直接展示给用户的短句。"""
        try:
            return self._run()
        except Exception:
            return LOGIN_FAILED
        finally:
            self._stop_server()

    def _run(self) -> str:
        self._port = _free_loopback_port()
        if not self._start_server():
            return LOGIN_START_FAILED
        if not self._wait_health():
            return LOGIN_START_FAILED
        auth_url = self._request_login_url()
        if auth_url is None:
            return LOGIN_URL_FAILED
        if not _open_browser(auth_url):
            return LOGIN_BROWSER_FAILED
        return self._poll_authenticated()

    def _start_server(self) -> bool:
        command = [
            *self._command,
            "--serve",
            "--port",
            str(self._port),
            "--auth",
            "none",
        ]
        kwargs: dict[str, Any] = {
            "args": command,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "shell": False,
        }
        if self._env is not None:
            kwargs["env"] = self._env
        if sys.platform == WINDOWS_PLATFORM and CREATE_NO_WINDOW:
            kwargs["creationflags"] = CREATE_NO_WINDOW
        try:
            proc = subprocess.Popen(**kwargs)
        except OSError:
            return False
        with self._lock:
            if self._cancel.is_set():
                should_stop = True
            else:
                self._proc = proc
                should_stop = False
        if should_stop:
            stop_process(proc)
            return False
        return True

    def _wait_health(self) -> bool:
        deadline = time.monotonic() + self._start_timeout_s
        url = f"http://127.0.0.1:{self._port}/api/v1/health"
        while time.monotonic() < deadline:
            if self._cancel.is_set() or self._server_dead():
                return False
            status, _payload = _request_json(url)
            if status == 200:
                return True
            time.sleep(HEALTH_POLL_S)
        return False

    def _request_login_url(self) -> str | None:
        url = f"http://127.0.0.1:{self._port}/api/v1/auth/account/login"
        status, payload = _request_json(
            url, method="POST", body={}, timeout=POST_LOGIN_TIMEOUT_S
        )
        if status != 200 or not isinstance(payload, dict):
            return None
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        auth_url = data.get("authUrl")
        if not isinstance(auth_url, str):
            return None
        cleaned = auth_url.strip()
        if not cleaned.startswith(("https://", "http://")):
            return None
        return cleaned

    def _poll_authenticated(self) -> str:
        deadline = time.monotonic() + self._timeout_s
        url = f"http://127.0.0.1:{self._port}/api/v1/auth/account/status"
        while time.monotonic() < deadline:
            if self._cancel.is_set():
                return LOGIN_CANCELLED_DETAIL
            if self._server_dead():
                return LOGIN_FAILED
            status, payload = _request_json(url)
            if status == 200 and _is_authenticated(payload):
                time.sleep(LOGIN_SUCCESS_SETTLE_S)
                return ""
            time.sleep(self._poll_s)
        return LOGIN_TIMEOUT_DETAIL

    def _server_dead(self) -> bool:
        with self._lock:
            proc = self._proc
        return proc is not None and proc.poll() is not None

    def _stop_server(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            stop_process(proc)


def _is_authenticated(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    data = payload.get("data")
    if not isinstance(data, dict):
        return False
    return data.get("authenticated") is True


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _request_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: float = REQUEST_TIMEOUT_S,
) -> tuple[int, object]:
    data = None
    headers = {REQUEST_HEADER: "1"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(65536)
            status = int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code), None
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, None
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, ValueError):
        payload = None
    return status, payload


def _open_browser(url: str) -> bool:
    try:
        if webbrowser.open(url, new=2):
            return True
    except Exception:
        pass
    if sys.platform == WINDOWS_PLATFORM:
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False
    return False
