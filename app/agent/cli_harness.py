"""本机 Agent CLI 的公共执行：解析真实入口、无头启动、读输出、取消进程树。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from abc import abstractmethod
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from app.agent.harness import (
    AgentHarness,
    HarnessError,
    HarnessInfo,
    HarnessStartError,
    ProgressCallback,
    RunOptions,
)
from app.agent.session_publish import (
    find_recent_session_id,
    session_id_from_line,
)
from app.core.logging_setup import get_logger

WINDOWS_PLATFORM = "win32"
CMD_SUFFIXES = {".cmd", ".bat"}
SCRIPT_SUFFIXES = {".js", ".mjs", ".cjs"}
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OUTPUT_FORMAT = "stream-json"
MAX_ERROR_CHARS = 160
TASKKILL_TIMEOUT_S = 5
MAX_CMD_BYTES = 8192
NODE_NAMES = ("node.exe", "node")
INTERPRETER_NAMES = {
    "cmd",
    "cmd.exe",
    "powershell",
    "powershell.exe",
    "pwsh",
    "pwsh.exe",
    "conhost.exe",
}
LOGIN_MARKERS = (
    "not logged",
    "please login",
    "please /login",
    "authentication required",
    "unauthorized",
    "未登录",
    "请先登录",
    "/login",
    "agent login",
)
_QUOTED_PATH_RE = re.compile(r'"([^"\r\n]+)"')
_DP0_RE = re.compile(r"%(?:~)?dp0%?", re.IGNORECASE)


class CliHarness(AgentHarness):
    """通过官方 CLI 无头模式执行任务，不读取本地登录凭据。"""

    missing_hint: str = "未检测到可用 CLI。"
    install_hint: str = ""
    ready_note: str = "已检测到官方 CLI，登录请在终端完成"
    empty_result: str = "Agent 返回为空"
    start_failed: str = "无法启动 Agent CLI"
    login_hint: str = "CLI 未登录或登录已失效，请在终端完成登录。"

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._session_id = ""
        self._run_started_at = 0.0

    def detect(self) -> HarnessInfo:
        """只检查官方独立入口是否能解析成可直接启动的命令。"""
        if self.resolve_launch() is None:
            return HarnessInfo(
                harness_id=self.harness_id,
                display_name=self.display_name,
                available=False,
                note=self.missing_hint,
                install_hint=self.install_hint,
            )
        return HarnessInfo(
            harness_id=self.harness_id,
            display_name=self.display_name,
            available=True,
            note=self.ready_message(),
            install_hint=self.install_hint,
        )

    def ready_message(self) -> str:
        """探测可用时显示的说明，子类可覆盖。"""
        return self.ready_note

    @abstractmethod
    def resolve_launch(self) -> list[str] | None:
        """返回可直接启动的 argv 前缀；解析失败时返回 None。"""

    @abstractmethod
    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数，不含可执行文件。"""

    def build_environment(self) -> dict[str, str] | None:
        """返回本次启动所需环境；None 表示原样继承当前进程环境。"""
        return None

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """把一行输出转成进度文本、工具名和最终结果。"""
        return parse_stream_line(line)

    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
        options: RunOptions | None = None,
    ) -> str:
        """启动官方 CLI 无头模式，读取 stdout。"""
        launch = self.resolve_launch()
        if launch is None:
            raise HarnessStartError(self.missing_hint)
        command = [*launch, *self.build_args(prompt, options)]
        self._session_id = ""
        self._run_started_at = time.time()
        proc = start_process(command, cwd, self.start_failed, env=self.build_environment())
        self._store_proc(proc)
        try:
            return read_run(
                proc,
                on_progress,
                timeout_s,
                self.cancel,
                parse_line=self._parse_and_capture,
                empty_result=self.empty_result,
                failure_detail=self.failure_detail,
            )
        finally:
            self._store_proc(None)
            self._ensure_session_id()

    def cancel(self) -> None:
        """终止当前 CLI 进程树。"""
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        stop_process(proc)

    def failure_detail(self, stderr: str, result_text: str, code: int) -> str:
        """把失败输出收成可给界面看的短句。"""
        blob = f"{stderr}\n{result_text}".strip()
        lowered = blob.lower()
        if any(marker in lowered for marker in LOGIN_MARKERS):
            return self.login_hint
        snippet = blob.replace("\n", " ")[:MAX_ERROR_CHARS]
        if snippet:
            return f"{self.display_name} 调用失败: {snippet}"
        return f"{self.display_name} 调用失败，退出码 {code}"

    def current_session_id(self) -> str:
        """返回本次 CLI 运行记下的会话 id。"""
        return self._session_id

    def _parse_and_capture(self, line: str) -> tuple[str, str, str]:
        found = session_id_from_line(line)
        if found:
            self._session_id = found
        return self.parse_line(line)

    def _ensure_session_id(self) -> None:
        if self._session_id:
            return
        found = find_recent_session_id(self.session_roots(), self._run_started_at)
        if found:
            self._session_id = found

    def session_roots(self) -> list[Path]:
        """子类返回会话 jsonl 所在的项目根目录；默认不扫盘。"""
        return []

    def _store_proc(self, proc: subprocess.Popen[str] | None) -> None:
        with self._lock:
            self._proc = proc


def find_launch(names: Sequence[str], candidates: Sequence[Path]) -> list[str] | None:
    """按 PATH 与候选路径查找入口，并解析成真实可执行命令。"""
    for name in names:
        found = resolve_launch(shutil.which(name))
        if found:
            return found
    for candidate in candidates:
        found = resolve_launch(str(candidate) if candidate.is_file() else None)
        if found:
            return found
    return None


def resolve_launch(path: str | None) -> list[str] | None:
    """把发现的 CLI 路径收成可直接 Popen 的 argv；解析不出真实入口时返回 None。"""
    if not path:
        return None
    resolved = Path(path)
    if not resolved.is_file():
        return None
    suffix = resolved.suffix.lower()
    if suffix in CMD_SUFFIXES:
        return resolve_cmd_wrapper(resolved)
    if suffix == ".ps1":
        return None
    if suffix in SCRIPT_SUFFIXES:
        node = find_node(resolved.parent)
        if node is None:
            return None
        return [node, str(resolved)]
    return [str(resolved)]


def resolve_cmd_wrapper(cmd_path: Path) -> list[str] | None:
    """从 npm 风格的 .cmd 包装里找出真实 .exe 或 node 脚本。"""
    try:
        raw = cmd_path.read_bytes()[:MAX_CMD_BYTES]
    except OSError:
        return None
    text = raw.decode("utf-8", errors="replace")
    base = str(cmd_path.parent)
    if not base.endswith(("\\", "/")):
        base += "\\"
    text = _DP0_RE.sub(lambda _match: base, text)
    paths = [item.strip() for item in _QUOTED_PATH_RE.findall(text) if item.strip()]
    exe = _first_existing(paths, lambda item: Path(item).suffix.lower() == ".exe")
    script = _first_existing(paths, lambda item: Path(item).suffix.lower() in SCRIPT_SUFFIXES)
    if exe and Path(exe).name.lower() not in INTERPRETER_NAMES | {"node.exe", "node"}:
        return [exe]
    if script:
        node = exe if exe and Path(exe).name.lower() in {"node.exe", "node"} else find_node(cmd_path.parent)
        if node is None:
            return None
        return [node, script]
    return None


def find_node(near: Path | None = None) -> str | None:
    """查找 node.exe；优先包装文件旁边的那份。"""
    if near is not None:
        local = near / "node.exe"
        if local.is_file():
            return str(local)
    for name in NODE_NAMES:
        found = shutil.which(name)
        if found and Path(found).is_file():
            return found
    return None


def decode_json_object(line: str) -> dict[str, Any] | None:
    """把一行输出解析成 JSON 对象；空行、非 JSON 或非对象时返回 None。"""
    raw = line.strip()
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def home_and_npm_candidates(names: Sequence[str]) -> tuple[Path, ...]:
    """收集用户目录与 npm 全局目录里的常见 CLI 入口。"""
    home = Path.home()
    items: list[Path] = []
    for name in names:
        items.append(home / ".local" / "bin" / f"{name}.exe")
        items.append(home / ".local" / "bin" / name)
        items.append(home / ".local" / "bin" / f"{name}.cmd")
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(items)
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        npm_dir = Path(appdata) / "npm"
        for name in names:
            items.extend(
                [
                    npm_dir / f"{name}.cmd",
                    npm_dir / f"{name}.exe",
                    npm_dir / name,
                ]
            )
    return tuple(items)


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
    return parse_stream_payload(payload)


def parse_stream_payload(payload: dict[str, Any]) -> tuple[str, str, str]:
    """解析一条已解码的 stream-json 事件。"""
    event_type = str(payload.get("type") or "")
    if event_type == "assistant":
        return _parse_assistant(payload)
    if event_type == "result":
        return _parse_result(payload)
    if event_type == "system":
        tool_name = str(payload.get("last_tool_name") or payload.get("tool_name") or "")
        return "", tool_name, ""
    tool_name = str(payload.get("tool_name") or payload.get("name") or "")
    if event_type in {"tool_call", "tool_use"} or payload.get("subtype") == "tool_call":
        return "", tool_name, ""
    return "", "", ""


def start_process(
    command: list[str],
    cwd: str,
    start_failed: str,
    env: dict[str, str] | None = None,
) -> subprocess.Popen[str]:
    """按参数列表启动进程，不经过 shell。"""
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
    if env is not None:
        kwargs["env"] = env
    if sys.platform == WINDOWS_PLATFORM and CREATE_NO_WINDOW:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    try:
        return subprocess.Popen(**kwargs)
    except OSError as exc:
        get_logger().error("agent_cli_start_failed")
        raise HarnessStartError(start_failed) from exc


def read_run(
    proc: subprocess.Popen[str],
    on_progress: ProgressCallback,
    timeout_s: float,
    cancel: Callable[[], None],
    *,
    parse_line: Callable[[str], tuple[str, str, str]],
    empty_result: str,
    failure_detail: Callable[[str, str, int], str],
) -> str:
    """读完 stdout/stderr，按退出码返回最终文本。"""
    chunks: list[str] = []
    result_text = ""
    stderr_chunks: list[str] = []
    stderr_errors: list[BaseException] = []
    code = -1
    stderr = ""
    stderr_thread = threading.Thread(
        target=_collect_stderr,
        args=(proc, stderr_chunks, stderr_errors),
        daemon=True,
    )
    timer = threading.Timer(timeout_s, cancel)
    timer.daemon = True
    stderr_thread.start()
    timer.start()
    try:
        try:
            result_text = _consume_stdout(proc, on_progress, chunks, parse_line)
            code = proc.wait()
            stderr_thread.join(timeout=TASKKILL_TIMEOUT_S)
            if stderr_errors:
                raise stderr_errors[0]
            stderr = "".join(stderr_chunks)
        except HarnessError:
            raise
        except Exception as exc:
            _cancel_if_running(proc, cancel)
            raise HarnessError("无法读取 Agent 输出") from exc
    finally:
        timer.cancel()
    _wait_if_needed(proc, cancel)
    if code != 0:
        raise HarnessError(failure_detail(stderr, result_text, code))
    final = result_text.strip() or "".join(chunks).strip()
    if not final:
        raise HarnessError(empty_result)
    return final


def _wait_if_needed(proc: subprocess.Popen[str], cancel: Callable[[], None]) -> None:
    if proc.returncode is not None:
        return
    try:
        proc.wait()
    except Exception as exc:
        _cancel_if_running(proc, cancel)
        raise HarnessError("无法读取 Agent 输出") from exc


def _cancel_if_running(proc: subprocess.Popen[str], cancel: Callable[[], None]) -> None:
    if proc.poll() is None:
        cancel()


def stop_process(proc: subprocess.Popen[str]) -> None:
    """结束进程及其子进程。"""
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
            get_logger().error("agent_cli_taskkill_failed")
    try:
        proc.kill()
    except OSError:
        get_logger().error("agent_cli_kill_failed")


def _consume_stdout(
    proc: subprocess.Popen[str],
    on_progress: ProgressCallback,
    chunks: list[str],
    parse_line: Callable[[str], tuple[str, str, str]],
) -> str:
    result_text = ""
    stdout = proc.stdout
    if stdout is None:
        return result_text
    for line in stdout:
        progress, tool_name, piece = parse_line(line)
        if tool_name:
            on_progress("tool", tool_name)
        if progress:
            chunks.append(progress)
            on_progress("text", progress)
        if piece:
            result_text = piece
    return result_text


def _collect_stderr(
    proc: subprocess.Popen[str],
    chunks: list[str],
    errors: list[BaseException],
) -> None:
    stderr = proc.stderr
    if stderr is None:
        return
    try:
        chunks.append(stderr.read() or "")
    except Exception as exc:
        errors.append(exc)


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
    if kind in {"tool_use", "tool_call"}:
        return "", str(item.get("name") or item.get("tool_name") or "")
    return "", ""


def _parse_result(payload: dict[str, Any]) -> tuple[str, str, str]:
    result = payload.get("result")
    if result is None:
        result = payload.get("error") or payload.get("text") or ""
    text = str(result).strip()
    if payload.get("is_error") or str(payload.get("subtype") or "") == "error":
        return text, "", text
    return text, "", text


def _first_existing(paths: Sequence[str], predicate: Callable[[str], bool]) -> str | None:
    for item in paths:
        if not predicate(item):
            continue
        candidate = Path(item)
        if candidate.is_file():
            return str(candidate)
    return None
