"""OpenAI Codex 官方 CLI 适配器：只启动本机 codex exec 无头模式。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "codex"
DISPLAY_NAME = "Codex CLI"
CLI_NAMES = ("codex",)
WINDOWS_PLATFORM = "win32"
SANDBOX_MODE = "workspace-write"
INSTALL_HINT = "请安装 Codex CLI，然后在终端运行 codex 并完成登录。"
MISSING_HINT = "未检测到官方 Codex CLI。"
LOGIN_HINT = "Codex CLI 未登录或登录已失效，请在终端运行 codex 并完成登录。"
MESSAGE_TYPES = {"agent_message", "assistant_message"}
TOOL_TYPES = {"command_execution", "file_change", "mcp_tool_call", "web_search"}


class CodexCliHarness(CliHarness):
    """通过官方 codex CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Codex CLI，登录请在终端完成"
    empty_result = "Codex CLI 返回为空"
    start_failed = "无法启动 Codex CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 codex 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；工作区可写，不使用 danger-full-access。"""
        return ["exec", "--json", "--sandbox", SANDBOX_MODE, prompt]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 codex exec JSONL 事件。"""
        return parse_codex_line(line)


def parse_codex_line(line: str) -> tuple[str, str, str]:
    """把一行 codex JSONL 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type in {"item.started", "item.updated", "item.completed"}:
        return _parse_codex_item(event_type, payload.get("item"))
    if event_type in {"turn.failed", "error"}:
        text = str(payload.get("message") or payload.get("error") or "").strip()
        return text, "", text
    return "", "", ""


def _parse_codex_item(event_type: str, item: object) -> tuple[str, str, str]:
    if not isinstance(item, dict):
        return "", "", ""
    item_type = str(item.get("type") or item.get("item_type") or "")
    if item_type in TOOL_TYPES:
        name = str(item.get("name") or item.get("command") or item_type)
        return "", name, ""
    if item_type not in MESSAGE_TYPES:
        return "", "", ""
    text = str(item.get("text") or "").strip()
    if event_type == "item.completed" and text:
        return text, "", text
    return text, "", ""


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(items)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        items.append(Path(local) / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe")
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        npm_root = Path(appdata) / "npm" / "node_modules" / "@openai" / "codex"
        items.append(npm_root / "bin" / "codex.exe")
    return tuple(items)
