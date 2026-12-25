"""MiniMax Code 官方 CLI 适配器：只启动本机 mcode exec 无头模式。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "minimax"
DISPLAY_NAME = "MiniMax Code"
CLI_NAMES = ("mcode",)
WINDOWS_PLATFORM = "win32"
OUTPUT_FORMAT = "stream-json"
PERMISSION_POLICY = "smart"
INSTALL_HINT = "请安装 MiniMax Code CLI，然后在终端运行 mcode login。"
MISSING_HINT = "未检测到官方 MiniMax Code CLI。"
LOGIN_HINT = "MiniMax Code 未登录或登录已失效，请在终端运行 mcode login。"


class MiniMaxCliHarness(CliHarness):
    """通过官方 mcode CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 MiniMax Code CLI，登录请在终端完成"
    empty_result = "MiniMax Code 返回为空"
    start_failed = "无法启动 MiniMax Code CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 mcode 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；使用默认 smart 权限，不加 full。"""
        return [
            "exec",
            "--output-format",
            OUTPUT_FORMAT,
            "--permission",
            PERMISSION_POLICY,
            prompt,
        ]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 mcode stream-json 事件。"""
        return parse_minimax_line(line)


def parse_minimax_line(line: str) -> tuple[str, str, str]:
    """把一行 mcode stream-json 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type in {"item.started", "item.updated", "item.completed"}:
        return _parse_minimax_item(event_type, payload.get("item"))
    if event_type == "exec.completed":
        text = _minimax_exec_output(payload)
        return text, "", text
    if event_type == "turn.failed":
        text = str(payload.get("error") or payload.get("message") or "").strip()
        return text, "", text
    return "", "", ""


def _parse_minimax_item(event_type: str, item: object) -> tuple[str, str, str]:
    if not isinstance(item, dict):
        return "", "", ""
    item_type = str(item.get("type") or "")
    if item_type == "tool_call":
        return "", str(item.get("name") or item.get("tool") or ""), ""
    if item_type != "agent_message":
        return "", "", ""
    delta = str(item.get("contentDelta") or "")
    text = str(item.get("content") or item.get("text") or "").strip()
    if event_type == "item.completed" and text:
        return text, "", text
    return delta or text, "", ""


def _minimax_exec_output(payload: dict[str, Any]) -> str:
    result = payload.get("result")
    if isinstance(result, dict):
        text = str(result.get("output") or result.get("error") or "").strip()
        if text:
            return text
    return str(payload.get("output") or "").strip()


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    home = Path.home()
    items.extend(
        [
            home / ".minimax-code" / "bin" / "mcode.exe",
            home / ".minimax-code" / "bin" / "mcode.cmd",
            home / ".minimax-code" / "mcode.cmd",
            home / ".minimax-code" / "mcode.exe",
        ]
    )
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(items)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        items.append(Path(local) / "minimax-code" / "mcode.cmd")
    return tuple(items)
