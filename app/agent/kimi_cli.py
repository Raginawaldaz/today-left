"""Kimi Code 官方 CLI 适配器：只启动本机 kimi 无头模式。"""

from __future__ import annotations

from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "kimi"
DISPLAY_NAME = "Kimi Code"
CLI_NAMES = ("kimi",)
OUTPUT_FORMAT = "stream-json"
INSTALL_HINT = "请安装 Kimi Code CLI，然后在终端运行 kimi 并完成登录。"
MISSING_HINT = "未检测到官方 Kimi Code CLI。"
LOGIN_HINT = "Kimi Code 未登录或登录已失效，请在终端运行 kimi 并完成登录。"


class KimiCliHarness(CliHarness):
    """通过官方 kimi CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Kimi Code CLI，登录请在终端完成"
    empty_result = "Kimi Code 返回为空"
    start_failed = "无法启动 Kimi Code CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 kimi 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；不额外附加 --yolo 或 --auto。"""
        return ["-p", prompt, "--output-format", OUTPUT_FORMAT]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 kimi stream-json 消息。"""
        return parse_kimi_line(line)


def parse_kimi_line(line: str) -> tuple[str, str, str]:
    """把一行 kimi stream-json 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    if str(payload.get("role") or "") != "assistant":
        return "", "", ""
    text = str(payload.get("content") or "").strip()
    tool_name = _kimi_tool_name(payload.get("tool_calls"))
    return text, tool_name, text


def _kimi_tool_name(tool_calls: object) -> str:
    if not isinstance(tool_calls, list) or not tool_calls:
        return ""
    first = tool_calls[0]
    if not isinstance(first, dict):
        return ""
    function = first.get("function")
    if isinstance(function, dict):
        return str(function.get("name") or "")
    return str(first.get("name") or "")


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    home = Path.home()
    items.extend(
        [
            home / ".kimi-code" / "bin" / "kimi.exe",
            home / ".kimi-code" / "bin" / "kimi",
        ]
    )
    return tuple(items)
