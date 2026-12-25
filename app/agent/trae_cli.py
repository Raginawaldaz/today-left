"""TRAE 官方 CLI 适配器：只启动本机 traecli exec 无头模式。"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, home_and_npm_candidates, resolve_launch
from app.agent.harness import RunOptions

HARNESS_ID = "trae"
DISPLAY_NAME = "TRAE CLI"
CLI_NAMES = ("traecli",)
WINDOWS_PLATFORM = "win32"
SANDBOX_MODE = "workspace-write"
INSTALL_HINT = "请安装 TRAE CLI，然后在终端运行 traecli 并完成登录。"
MISSING_HINT = "未检测到官方 TRAE CLI。"
LOGIN_HINT = "TRAE CLI 未登录或登录已失效，请在终端运行 traecli 并完成登录。"
MESSAGE_TYPES = {"agent_message", "assistant_message"}
TOOL_TYPES = {"command_execution", "file_change", "mcp_tool_call", "web_search"}
REJECTED_STEMS = {"trae", "trae-cli", "trae-agent"}


class TraeCliHarness(CliHarness):
    """通过官方 traecli 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 TRAE CLI，登录请在终端完成"
    empty_result = "TRAE CLI 返回为空"
    start_failed = "无法启动 TRAE CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 traecli 入口，跳过 IDE 与开源 trae-agent。"""
        return _find_trae_launch()

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；工作区可写，不使用 danger-full-access。"""
        return ["exec", "--json", "--sandbox", SANDBOX_MODE, prompt]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 traecli exec JSONL 事件。"""
        return parse_trae_line(line)


def parse_trae_line(line: str) -> tuple[str, str, str]:
    """把一行 traecli JSONL 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type in {"item.started", "item.updated", "item.completed"}:
        return _parse_trae_item(event_type, payload.get("item"))
    if event_type in {"turn.failed", "error"}:
        text = str(payload.get("message") or payload.get("error") or "").strip()
        return text, "", text
    return "", "", ""


def _parse_trae_item(event_type: str, item: object) -> tuple[str, str, str]:
    if not isinstance(item, dict):
        return "", "", ""
    item_type = str(item.get("type") or item.get("item_type") or "")
    if item_type in TOOL_TYPES:
        name = str(
            item.get("name") or item.get("tool") or item.get("command") or item_type
        )
        return "", name, ""
    if item_type not in MESSAGE_TYPES:
        return "", "", ""
    text = str(item.get("text") or "").strip()
    if event_type == "item.completed" and text:
        return text, "", text
    return text, "", ""


def _find_trae_launch() -> list[str] | None:
    for name in CLI_NAMES:
        found = _accepted_trae_launch(resolve_launch(shutil.which(name)))
        if found:
            return found
    for candidate in _cli_candidates():
        path = str(candidate) if candidate.is_file() else None
        found = _accepted_trae_launch(resolve_launch(path))
        if found:
            return found
    return None


def _accepted_trae_launch(launch: list[str] | None) -> list[str] | None:
    if launch is None:
        return None
    if _is_rejected_trae(launch[-1]):
        return None
    return launch


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(items)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        bin_dir = Path(local) / "Programs" / "TraeCLI" / "bin"
        items.extend(
            [
                bin_dir / "traex.exe",
                bin_dir / "traecli.cmd",
                bin_dir / "traecli.exe",
            ]
        )
    return tuple(items)


def _is_rejected_trae(path: str) -> bool:
    lowered = path.replace("/", "\\").lower()
    if Path(path).stem.lower() in REJECTED_STEMS:
        return True
    if "trae-agent" in lowered:
        return True
    return "\\programs\\trae\\" in lowered and "\\programs\\traecli\\" not in lowered
