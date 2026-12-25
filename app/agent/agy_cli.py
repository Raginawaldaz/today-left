"""Antigravity agy 官方 CLI 适配器：只启动本机 agy 无头模式。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from app.agent.cli_harness import OUTPUT_FORMAT, CliHarness, find_launch
from app.agent.harness import MODE_PLAN, RunOptions, chosen_options

HARNESS_ID = "agy"
DISPLAY_NAME = "Antigravity"
CLI_NAMES = ("agy",)
WINDOWS_PLATFORM = "win32"
AGENT_MODE = "accept-edits"
PLAN_MODE = "plan"
INSTALL_HINT = "请安装 Antigravity CLI（agy），然后在终端运行 agy login。"
MISSING_HINT = "未检测到官方 Antigravity CLI。"
LOGIN_HINT = "Antigravity 未登录或登录已失效，请在终端运行 agy login。"


class AgyCliHarness(CliHarness):
    """通过官方 agy CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Antigravity CLI，登录请在终端完成"
    empty_result = "Antigravity 返回为空"
    start_failed = "无法启动 Antigravity CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 agy 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数。agy 的 -p 会吃掉下一个参数，所以 prompt 必须写成 -p=...。"""
        chosen = chosen_options(options)
        mode = PLAN_MODE if chosen.mode == MODE_PLAN else AGENT_MODE
        args = [
            "--mode",
            mode,
            "--output-format",
            OUTPUT_FORMAT,
        ]
        if chosen.model:
            args.extend(["--model", chosen.model])
        if chosen.effort:
            args.extend(["--effort", chosen.effort])
        args.append(f"-p={prompt}")
        return args

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 agy 的 event/step_update/result 流。"""
        return parse_agy_line(line)


def parse_agy_line(line: str) -> tuple[str, str, str]:
    """把一行 agy stream-json 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw, "", ""
    if not isinstance(payload, dict):
        return "", "", ""
    event = str(payload.get("event") or "")
    if event == "step_update":
        return _parse_agy_step(payload.get("step_update"))
    if event == "result":
        return _parse_agy_result(payload.get("result"))
    return "", "", ""


def _parse_agy_step(update: object) -> tuple[str, str, str]:
    if not isinstance(update, dict):
        return "", "", ""
    step_type = str(update.get("step_type") or "")
    tool_name = str(update.get("tool_name") or update.get("name") or "")
    if "tool" in step_type and tool_name:
        return "", tool_name, ""
    text = str(update.get("text_delta") or "")
    return text, "", ""


def _parse_agy_result(result: object) -> tuple[str, str, str]:
    if not isinstance(result, dict):
        text = str(result or "").strip()
        return text, "", text
    response = str(result.get("response") or result.get("error") or "").strip()
    status = str(result.get("status") or "")
    if status and status.upper() not in {"SUCCESS", "OK"}:
        detail = response or status
        return detail, "", detail
    return response, "", response


def _cli_candidates() -> tuple[Path, ...]:
    home = Path.home()
    items: list[Path] = [
        home / ".local" / "bin" / "agy.exe",
        home / ".local" / "bin" / "agy",
    ]
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(items)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        items.append(Path(local) / "agy" / "bin" / "agy.exe")
    return tuple(items)
