"""DeepSeek Harness 官方 CLI 适配器：只启动本机 dsh headless 模式。"""

from __future__ import annotations

from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "dsh"
DISPLAY_NAME = "DeepSeek Harness"
CLI_NAMES = ("dsh",)
HEADLESS_PROFILE = "headless"
PERMISSION_MODE = "workspace-write"
INSTALL_HINT = "请安装 DeepSeek Harness CLI（dsh），然后在终端完成登录或配置。"
MISSING_HINT = "未检测到官方 DeepSeek Harness CLI。"
LOGIN_HINT = "DeepSeek Harness 未登录或登录已失效，请在终端完成登录。"


class DshCliHarness(CliHarness):
    """通过官方 dsh CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 DeepSeek Harness CLI，登录请在终端完成"
    empty_result = "DeepSeek Harness 返回为空"
    start_failed = "无法启动 DeepSeek Harness CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 dsh 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装 headless 调用参数；工作区可写，不关闭审批。"""
        return [
            "--profile",
            HEADLESS_PROFILE,
            "--json",
            "--permission-mode",
            PERMISSION_MODE,
            prompt,
        ]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 dsh JSON 事件流。"""
        return parse_dsh_line(line)


def parse_dsh_line(line: str) -> tuple[str, str, str]:
    """把一行 dsh JSON 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type == "text":
        return str(payload.get("text") or ""), "", ""
    if event_type == "tool_call":
        return "", str(payload.get("tool") or ""), ""
    if event_type == "final":
        text = str(payload.get("text") or "").strip()
        return text, "", text
    if event_type == "error":
        text = str(payload.get("message") or payload.get("text") or "").strip()
        return text, "", text
    return "", "", ""


def _cli_candidates() -> tuple[Path, ...]:
    return home_and_npm_candidates(CLI_NAMES)
