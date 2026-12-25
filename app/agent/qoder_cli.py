"""Qoder 官方 CLI 适配器：只启动本机 qodercli 无头模式。"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.agent.cli_harness import CliHarness, decode_json_object, home_and_npm_candidates, resolve_launch
from app.agent.harness import RunOptions

HARNESS_ID = "qoder"
DISPLAY_NAME = "Qoder"
CLI_NAMES = ("qodercli", "qoder")
OUTPUT_FORMAT = "stream-json"
PERMISSION_MODE = "accept_edits"
INSTALL_HINT = "请安装 Qoder CLI，然后在终端运行 qodercli 并完成登录。"
MISSING_HINT = "未检测到官方 Qoder CLI。"
LOGIN_HINT = "Qoder CLI 未登录或登录已失效，请在终端运行 qodercli 并完成登录。"
IDE_DIR_MARKERS = ("\\programs\\qoder\\", "/programs/qoder/")
TOOL_TYPES = {"function", "tool_use", "tool_call"}


class QoderCliHarness(CliHarness):
    """通过官方 qodercli 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Qoder CLI，登录请在终端完成"
    empty_result = "Qoder 返回为空"
    start_failed = "无法启动 Qoder CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 qodercli 入口，跳过 Qoder IDE。"""
        return find_qoder_launch(CLI_NAMES, _cli_candidates(), _is_qoder_ide)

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
        """解析 qoder stream-json 事件。"""
        return parse_qoder_line(line)


def parse_qoder_line(line: str) -> tuple[str, str, str]:
    """把一行 qoder stream-json 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type == "assistant":
        return _parse_qoder_assistant(payload)
    if event_type == "result":
        text = _qoder_result_text(payload)
        return text, "", text
    if event_type == "error":
        text = str(payload.get("message") or payload.get("error") or "").strip()
        return text, "", text
    return "", "", ""


def find_qoder_launch(
    names: tuple[str, ...],
    candidates: tuple[Path, ...],
    rejected: Callable[[str], bool],
) -> list[str] | None:
    """按名称与候选路径查找入口，并跳过被拒绝的路径。"""
    for name in names:
        found = _accepted_launch(resolve_launch(shutil.which(name)), rejected)
        if found:
            return found
    for candidate in candidates:
        path = str(candidate) if candidate.is_file() else None
        found = _accepted_launch(resolve_launch(path), rejected)
        if found:
            return found
    return None


def _accepted_launch(
    launch: list[str] | None,
    rejected: Callable[[str], bool],
) -> list[str] | None:
    if launch is None:
        return None
    if rejected(launch[-1]):
        return None
    return launch


def _parse_qoder_assistant(payload: dict[str, Any]) -> tuple[str, str, str]:
    message = payload.get("message")
    content: Any = payload.get("content")
    if isinstance(message, dict):
        content = message.get("content", content)
    if isinstance(content, str):
        return content.strip(), "", ""
    if not isinstance(content, list):
        return "", "", ""
    texts: list[str] = []
    tool_name = ""
    for item in content:
        text, tool = _qoder_content_piece(item)
        if text:
            texts.append(text)
        if tool:
            tool_name = tool
    return "".join(texts).strip(), tool_name, ""


def _qoder_content_piece(item: object) -> tuple[str, str]:
    if not isinstance(item, dict):
        return "", ""
    kind = str(item.get("type") or "")
    if kind == "text":
        return str(item.get("text") or ""), ""
    if kind in TOOL_TYPES:
        return "", str(item.get("name") or item.get("tool_name") or "")
    return "", ""


def _qoder_result_text(payload: dict[str, Any]) -> str:
    text = str(payload.get("result") or "").strip()
    if text:
        return text
    message = payload.get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    texts = [
        str(item.get("text") or "")
        for item in content
        if isinstance(item, dict) and str(item.get("type") or "") == "text"
    ]
    return "".join(texts).strip()


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    home = Path.home()
    native_dir = home / ".qoder" / "bin" / "qodercli"
    items.extend(
        [
            native_dir / "qodercli.exe",
            native_dir / "qodercli",
        ]
    )
    return tuple(items)


def _is_qoder_ide(path: str) -> bool:
    lowered = path.replace("/", "\\").lower()
    return any(marker.replace("/", "\\") in lowered for marker in IDE_DIR_MARKERS)
