"""Muse Code 官方 CLI 适配器：只启动本机 muse exec 无头模式。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "muse"
DISPLAY_NAME = "Muse Code"
CLI_NAMES = ("muse",)
WINDOWS_PLATFORM = "win32"
NATIVE_GLOB = "muse-bin-*.exe"
INSTALL_HINT = "请安装 Muse Code CLI，然后在终端运行 muse 并完成登录。"
MISSING_HINT = "未检测到官方 Muse Code CLI。"
LOGIN_HINT = "Muse Code 未登录或登录已失效，请在终端运行 muse 并完成登录。"


class MuseCliHarness(CliHarness):
    """通过官方 muse CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Muse Code CLI，登录请在终端完成"
    empty_result = "Muse Code 返回为空"
    start_failed = "无法启动 Muse Code CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 muse 入口；Windows 优先使用同目录原生 exe。"""
        native = _native_muse_binary()
        if native is not None:
            return [native]
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；不加 --yolo。"""
        return ["exec", "--json", prompt]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 muse JSONL 事件。"""
        return parse_muse_line(line)


def parse_muse_line(line: str) -> tuple[str, str, str]:
    """把一行 muse JSONL 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    payload_type = str(payload.get("payload_type") or payload.get("type") or "")
    body = payload.get("payload")
    data = body if isinstance(body, dict) else payload
    if payload_type == "run.output.delta":
        return str(data.get("text") or ""), "", ""
    if payload_type == "tool.result":
        return "", _muse_tool_name(data), ""
    if payload_type.startswith("run.terminal."):
        text = str(data.get("text") or data.get("reason") or "").strip()
        return text, "", text
    return "", "", ""


def _muse_tool_name(data: dict[str, Any]) -> str:
    facts = data.get("correlation_facts")
    if isinstance(facts, dict):
        return str(facts.get("tool_name") or "")
    return str(data.get("tool_name") or data.get("name") or "")


def find_muse_native(install_dir: Path) -> str | None:
    """在安装目录里找最新的 muse-bin 原生可执行文件。"""
    if not install_dir.is_dir():
        return None
    matched = [item for item in install_dir.glob(NATIVE_GLOB) if item.is_file()]
    if not matched:
        return None
    matched.sort(key=lambda item: item.name, reverse=True)
    return str(matched[0])


def _native_muse_binary() -> str | None:
    for directory in _muse_install_dirs():
        found = find_muse_native(directory)
        if found:
            return found
    return None


def _muse_install_dirs() -> tuple[Path, ...]:
    dirs: list[Path] = [Path.home() / ".local" / "bin"]
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(dirs)
    local = os.environ.get("LOCALAPPDATA", "")
    custom = os.environ.get("MUSE_INSTALL_DIR", "")
    if custom:
        dirs.append(Path(custom))
    if local:
        dirs.append(Path(local) / "Programs" / "muse")
    return tuple(dirs)


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    for directory in _muse_install_dirs():
        items.extend(
            [
                directory / "muse.exe",
                directory / "muse.cmd",
                directory / "muse",
            ]
        )
        native = find_muse_native(directory)
        if native:
            items.append(Path(native))
    return tuple(items)
