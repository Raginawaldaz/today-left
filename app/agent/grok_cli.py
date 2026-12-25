"""Grok Build 官方 CLI 适配器：只启动独立安装的 grok 无头模式。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "grok"
DISPLAY_NAME = "Grok Build"
CLI_NAMES = ("grok",)
OUTPUT_FORMAT = "streaming-json"
PERMISSION_MODE = "acceptEdits"
INSTALL_HINT = "请安装 Grok Build CLI，然后在终端运行 grok 并完成登录。"
MISSING_HINT = "未检测到官方 Grok Build CLI。"
LOGIN_HINT = "Grok Build 未登录或登录已失效，请在终端运行 grok 并完成登录。"
CURSOR_MARKERS = ("\\cursor\\", "/cursor/", "\\cursor-agent\\", "/cursor-agent/", "grok-build")


class GrokCliHarness(CliHarness):
    """通过官方 grok CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Grok Build CLI，登录请在终端完成"
    empty_result = "Grok Build 返回为空"
    start_failed = "无法启动 Grok Build CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 grok 入口，跳过 Cursor 目录里的包装命令。"""
        launch = find_launch(CLI_NAMES, _cli_candidates())
        if launch is None:
            return None
        if _is_cursor_wrapper(launch[-1]):
            return None
        return launch

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；允许改文件，不跳过权限检查。"""
        return [
            "-p",
            prompt,
            "--output-format",
            OUTPUT_FORMAT,
            "--permission-mode",
            PERMISSION_MODE,
        ]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 grok streaming-json 事件。"""
        return parse_grok_line(line)


def parse_grok_line(line: str) -> tuple[str, str, str]:
    """把一行 grok streaming-json 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type == "text":
        return str(payload.get("data") or payload.get("text") or ""), "", ""
    if event_type == "tool_call":
        return "", str(payload.get("toolName") or payload.get("title") or ""), ""
    if event_type == "result":
        text = str(payload.get("result") or payload.get("text") or "").strip()
        return text, "", text
    if event_type == "error":
        text = str(payload.get("message") or "").strip()
        return text, "", text
    if event_type == "assistant":
        return _parse_grok_assistant(payload)
    return "", "", ""


def _parse_grok_assistant(payload: dict[str, Any]) -> tuple[str, str, str]:
    message = payload.get("message")
    content = message.get("content") if isinstance(message, dict) else payload.get("content")
    if isinstance(content, str):
        text = content.strip()
        return text, "", ""
    if not isinstance(content, list):
        return "", "", ""
    texts: list[str] = []
    tool_name = ""
    for item in content:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if kind == "text":
            texts.append(str(item.get("text") or ""))
        if kind in {"tool_use", "tool_call"}:
            tool_name = str(item.get("name") or item.get("tool_name") or "")
    return "".join(texts).strip(), tool_name, ""


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    home = Path.home()
    items.extend(
        [
            home / ".grok" / "bin" / "grok.exe",
            home / ".grok" / "bin" / "grok",
        ]
    )
    return tuple(items)


def _is_cursor_wrapper(path: str) -> bool:
    lowered = path.replace("/", "\\").lower()
    return any(marker.replace("/", "\\") in lowered for marker in CURSOR_MARKERS)
