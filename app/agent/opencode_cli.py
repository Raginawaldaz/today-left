"""opencode 官方 CLI 适配器：只启动本机 opencode run JSON 无头模式。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import MODE_PLAN, HarnessError, ProgressCallback, RunOptions, chosen_options

HARNESS_ID = "opencode"
DISPLAY_NAME = "opencode"
CLI_NAMES = ("opencode",)
WINDOWS_PLATFORM = "win32"
FORMAT_JSON = "json"
PLAN_AGENT = "plan"
INSTALL_HINT = "请安装 opencode（npm i -g opencode-ai），然后在终端运行 opencode auth login 完成登录。"
MISSING_HINT = "未检测到官方 opencode CLI。"
LOGIN_HINT = "opencode 未登录或登录已失效，请在终端运行 opencode auth login 完成登录。"


class OpencodeCliHarness(CliHarness):
    """通过官方 opencode CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 opencode CLI，登录请在终端完成"
    empty_result = "opencode 返回为空"
    start_failed = "无法启动 opencode CLI"
    login_hint = LOGIN_HINT

    def __init__(self) -> None:
        super().__init__()
        self._json_failure = ""

    def resolve_launch(self) -> list[str] | None:
        """查找官方 opencode 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装 JSON 无头调用参数；Plan 模式使用内置只读的 plan agent。"""
        chosen = chosen_options(options)
        args = ["run", "--format", FORMAT_JSON]
        if chosen.model:
            args.extend(["--model", chosen.model])
        if chosen.mode == MODE_PLAN:
            args.extend(["--agent", PLAN_AGENT])
        args.append(prompt)
        return args

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 opencode JSON 事件流，并记下 error 事件。"""
        progress, tool_name, result, failure = parse_opencode_line(line)
        if failure:
            self._json_failure = failure
        return progress, tool_name, result

    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
        options: RunOptions | None = None,
    ) -> str:
        """JSON 模式出错时进程仍可能退出 0，因此额外检查 error 事件。"""
        self._json_failure = ""
        try:
            result = super().run(prompt, cwd, on_progress, timeout_s, options)
        except HarnessError:
            if self._json_failure:
                raise HarnessError(self._json_failure) from None
            raise
        if self._json_failure:
            raise HarnessError(self._json_failure)
        return result


def parse_opencode_line(line: str) -> tuple[str, str, str, str]:
    """把一行 opencode JSON 转成进度、工具名、最终结果和失败说明。"""
    raw = line.strip()
    if not raw:
        return "", "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", "", ""
    event_type = str(payload.get("type") or "")
    if event_type == "text":
        text = _part_text(payload.get("part"))
        return text, "", text, ""
    if event_type == "tool_use":
        return "", _part_tool(payload.get("part")), "", ""
    if event_type == "error":
        return "", "", "", _error_detail(payload.get("error"))
    return "", "", "", ""


def _part_text(part: object) -> str:
    if not isinstance(part, dict):
        return ""
    return str(part.get("text") or "").strip()


def _part_tool(part: object) -> str:
    if not isinstance(part, dict):
        return ""
    return str(part.get("tool") or part.get("name") or "")


def _error_detail(error: object) -> str:
    if isinstance(error, str):
        return error.strip() or "opencode 调用失败"
    if not isinstance(error, dict):
        return "opencode 调用失败"
    data = error.get("data")
    if isinstance(data, dict) and data.get("message"):
        return str(data["message"]).strip()
    message = str(error.get("message") or error.get("name") or "").strip()
    return message or "opencode 调用失败"


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    home_bin = Path.home() / ".opencode" / "bin"
    items.extend([home_bin / "opencode.exe", home_bin / "opencode"])
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(items)
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        pkg = Path(appdata) / "npm" / "node_modules" / "opencode-ai" / "bin"
        items.extend([pkg / "opencode.exe", pkg / "opencode"])
    return tuple(items)
