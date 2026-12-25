"""WorkBuddy 官方独立 CLI 适配器：只启动未修改的 codebuddy 无头模式。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.agent_harness import (
    AgentHarness,
    HarnessError,
    HarnessInfo,
    HarnessStartError,
    ProgressCallback,
)
from app.logging_setup import get_logger

HARNESS_ID = "workbuddy"
DISPLAY_NAME = "WorkBuddy"
CLI_NAMES = ("codebuddy", "cbc")
WINDOWS_PLATFORM = "win32"
CMD_SUFFIXES = {".cmd", ".bat"}
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OUTPUT_FORMAT = "stream-json"
PERMISSION_MODE = "acceptEdits"
INSTALL_HINT = (
    "请安装官方独立 CLI：npm install -g @tencent-ai/codebuddy-code，"
    "然后在终端运行 codebuddy 并输入 /login。"
)
LOGIN_HINT = "WorkBuddy CLI 未登录或登录已失效，请在终端运行 codebuddy 并输入 /login。"
MISSING_HINT = "未检测到官方独立 WorkBuddy CLI。"
BUNDLED_MARKERS = ("workbuddy", "app.asar.unpacked")
LOGIN_MARKERS = (
    "not logged",
    "please login",
    "please /login",
    "authentication required",
    "unauthorized",
    "未登录",
    "请先登录",
    "/login",
)
MAX_ERROR_CHARS = 160
TASKKILL_TIMEOUT_S = 5


class WorkBuddyHarness(AgentHarness):
    """通过官方 codebuddy CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def detect(self) -> HarnessInfo:
        """只检查官方独立可执行文件是否存在。"""
        path = find_official_cli()
        if path is None:
            return HarnessInfo(
                harness_id=self.harness_id,
                display_name=self.display_name,
                available=False,
                note=MISSING_HINT,
                install_hint=INSTALL_HINT,
            )
        return HarnessInfo(
            harness_id=self.harness_id,
            display_name=self.display_name,
            available=True,
            note="已检测到官方独立 CLI，登录请在终端完成",
            install_hint=INSTALL_HINT,
        )

    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
    ) -> str:
        """启动官方 CLI 无头模式，读取 stdout 的 stream-json。"""
        cli_path = find_official_cli()
        if cli_path is None:
            raise HarnessStartError(MISSING_HINT)
        command = build_cli_command(cli_path, prompt)
        proc = _start_process(command, cwd)
        self._store_proc(proc)
        try:
            return _read_run(proc, on_progress, timeout_s, self.cancel)
        finally:
            self._store_proc(None)

    def cancel(self) -> None:
        """终止当前 CLI 进程树。"""
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        _stop_process(proc)

    def _store_proc(self, proc: subprocess.Popen[str] | None) -> None:
        with self._lock:
            self._proc = proc


def find_official_cli() -> str | None:
    """查找官方独立 CLI，跳过 WorkBuddy 桌面端捆绑路径。"""
    for name in CLI_NAMES:
        found = shutil.which(name)
        accepted = _accept_cli_path(found)
        if accepted:
            return accepted
    for candidate in _windows_cli_candidates():
        accepted = _accept_cli_path(str(candidate) if candidate.is_file() else None)
        if accepted:
            return accepted
    return None


def build_cli_command(cli_path: str, prompt: str) -> list[str]:
    """组装无头调用参数；Windows 的 .cmd 经 cmd.exe 传递，不拼 shell 字符串。"""
    args = [
        cli_path,
        "-p",
        prompt,
        "--output-format",
        OUTPUT_FORMAT,
        "--permission-mode",
        PERMISSION_MODE,
    ]
    suffix = Path(cli_path).suffix.lower()
    if sys.platform == WINDOWS_PLATFORM and suffix in CMD_SUFFIXES:
        return ["cmd.exe", "/d", "/c", *args]
    return args


def parse_stream_line(line: str) -> tuple[str, str, str]:
    """把一行 stream-json 转成进度文本、工具名和最终结果。

    Returns:
        (progress_text, tool_name, result_text)；没有对应字段时为空串。
    """
    raw = line.strip()
    if not raw:
        return "", "", ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw, "", ""
    if not isinstance(payload, dict):
        return "", "", ""
    return _parse_stream_payload(payload)


def _windows_cli_candidates() -> tuple[Path, ...]:
    if sys.platform != WINDOWS_PLATFORM:
        return ()
    appdata = os.environ.get("APPDATA", "")
    local = os.environ.get("LOCALAPPDATA", "")
    home = Path.home()
    items: list[Path] = []
    if appdata:
        npm_dir = Path(appdata) / "npm"
        items.extend(npm_dir / f"{name}.cmd" for name in CLI_NAMES)
        items.extend(npm_dir / f"{name}.exe" for name in CLI_NAMES)
    if local:
        bin_dir = Path(local) / "codebuddy" / "bin"
        items.extend(bin_dir / f"{name}.exe" for name in CLI_NAMES)
        items.extend(bin_dir / name for name in CLI_NAMES)
    items.append(home / ".local" / "bin" / "codebuddy")
    return tuple(items)


def _accept_cli_path(path: str | None) -> str | None:
    if not path:
        return None
    resolved = Path(path)
    if not resolved.is_file():
        return None
    if _is_bundled_cli(str(resolved)):
        return None
    return str(resolved)


def _is_bundled_cli(path: str) -> bool:
    lowered = path.replace("/", "\\").lower()
    return all(marker in lowered for marker in BUNDLED_MARKERS) or (
        "\\workbuddy\\" in lowered and "\\cli\\" in lowered
    )


def _start_process(command: list[str], cwd: str) -> subprocess.Popen[str]:
    kwargs: dict[str, Any] = {
        "args": command,
        "cwd": cwd,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "shell": False,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == WINDOWS_PLATFORM and CREATE_NO_WINDOW:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    try:
        return subprocess.Popen(**kwargs)
    except OSError as exc:
        get_logger().error("workbuddy_start_failed")
        raise HarnessStartError("无法启动 WorkBuddy CLI") from exc


def _read_run(
    proc: subprocess.Popen[str],
    on_progress: ProgressCallback,
    timeout_s: float,
    cancel: Callable[[], None],
) -> str:
    chunks: list[str] = []
    result_text = ""
    stderr_chunks: list[str] = []
    stderr_thread = threading.Thread(
        target=_collect_stderr,
        args=(proc, stderr_chunks),
        daemon=True,
    )
    timer = threading.Timer(timeout_s, cancel)
    timer.daemon = True
    stderr_thread.start()
    timer.start()
    try:
        result_text = _consume_stdout(proc, on_progress, chunks)
        code = proc.wait()
        stderr_thread.join(timeout=TASKKILL_TIMEOUT_S)
        stderr = "".join(stderr_chunks)
    finally:
        timer.cancel()
    if proc.returncode is None:
        proc.wait()
    if code != 0:
        raise HarnessError(_failure_detail(stderr, result_text, code))
    final = result_text.strip() or "".join(chunks).strip()
    if not final:
        raise HarnessError("WorkBuddy 返回为空")
    return final


def _consume_stdout(
    proc: subprocess.Popen[str],
    on_progress: ProgressCallback,
    chunks: list[str],
) -> str:
    result_text = ""
    stdout = proc.stdout
    if stdout is None:
        return result_text
    for line in stdout:
        progress, tool_name, piece = parse_stream_line(line)
        if tool_name:
            on_progress("tool", tool_name)
        if progress:
            chunks.append(progress)
            on_progress("text", progress)
        if piece:
            result_text = piece
    return result_text


def _collect_stderr(proc: subprocess.Popen[str], chunks: list[str]) -> None:
    stderr = proc.stderr
    if stderr is None:
        return
    chunks.append(stderr.read() or "")


def _parse_stream_payload(payload: dict[str, Any]) -> tuple[str, str, str]:
    event_type = str(payload.get("type") or "")
    if event_type == "assistant":
        return _parse_assistant(payload)
    if event_type == "result":
        return _parse_result(payload)
    if event_type == "system":
        tool_name = str(payload.get("last_tool_name") or "")
        return "", tool_name, ""
    return "", "", ""


def _parse_assistant(payload: dict[str, Any]) -> tuple[str, str, str]:
    message = payload.get("message")
    content: Any = payload.get("content")
    if isinstance(message, dict):
        content = message.get("content", content)
    texts: list[str] = []
    tool_name = ""
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for item in content:
            text, tool = _content_piece(item)
            if text:
                texts.append(text)
            if tool:
                tool_name = tool
    return "".join(texts).strip(), tool_name, ""


def _content_piece(item: object) -> tuple[str, str]:
    if not isinstance(item, dict):
        return "", ""
    kind = str(item.get("type") or "")
    if kind == "text":
        return str(item.get("text") or ""), ""
    if kind == "tool_use":
        return "", str(item.get("name") or "")
    return "", ""


def _parse_result(payload: dict[str, Any]) -> tuple[str, str, str]:
    result = payload.get("result")
    if result is None:
        result = payload.get("error") or ""
    text = str(result).strip()
    if payload.get("is_error") or str(payload.get("subtype") or "") == "error":
        return text, "", text
    return text, "", text


def _failure_detail(stderr: str, result_text: str, code: int) -> str:
    blob = f"{stderr}\n{result_text}".strip()
    lowered = blob.lower()
    if any(marker in lowered for marker in LOGIN_MARKERS):
        return LOGIN_HINT
    snippet = blob.replace("\n", " ")[:MAX_ERROR_CHARS]
    if snippet:
        return f"WorkBuddy 调用失败: {snippet}"
    return f"WorkBuddy 调用失败，退出码 {code}"


def _stop_process(proc: subprocess.Popen[str]) -> None:
    pid = proc.pid
    if sys.platform == WINDOWS_PLATFORM and pid:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                shell=False,
                capture_output=True,
                timeout=TASKKILL_TIMEOUT_S,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
            return
        except (OSError, subprocess.TimeoutExpired):
            get_logger().error("workbuddy_taskkill_failed")
    try:
        proc.kill()
    except OSError:
        get_logger().error("workbuddy_kill_failed")
