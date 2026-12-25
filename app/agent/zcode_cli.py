"""ZCode 官方 CLI 适配器：只启动本机 zcode 无头模式。"""

from __future__ import annotations

from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "zcode"
DISPLAY_NAME = "ZCode"
CLI_NAMES = ("zcode",)
OUTPUT_FORMAT = "stream-json"
EDIT_MODE = "edit"
INSTALL_HINT = "请安装 ZCode CLI，然后在终端运行 zcode login。"
MISSING_HINT = "未检测到官方 ZCode CLI。"
LOGIN_HINT = "ZCode 未登录或登录已失效，请在终端运行 zcode login。"


class ZcodeCliHarness(CliHarness):
    """通过官方 zcode CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 ZCode CLI，登录请在终端完成"
    empty_result = "ZCode 返回为空"
    start_failed = "无法启动 ZCode CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 zcode 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；显式使用 edit，避免默认 yolo。"""
        return [
            "--prompt",
            prompt,
            "--mode",
            EDIT_MODE,
            "--output-format",
            OUTPUT_FORMAT,
        ]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 zcode stream-json 事件。"""
        return parse_zcode_line(line)


def parse_zcode_line(line: str) -> tuple[str, str, str]:
    """把一行 zcode stream-json 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type in {"tool_call", "tool_use"}:
        return "", str(payload.get("name") or payload.get("tool") or ""), ""
    if event_type in {"text", "assistant", "message"}:
        text = str(payload.get("text") or payload.get("content") or payload.get("response") or "")
        return text, "", ""
    if event_type == "result":
        text = str(payload.get("response") or payload.get("text") or "").strip()
        return text, "", text
    return "", "", ""


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    home = Path.home()
    items.extend(
        [
            home / ".zcode" / "bin" / "zcode.exe",
            home / ".zcode" / "bin" / "zcode",
            home / ".zcode" / "runtime" / "zcode.exe",
            home / ".zcode" / "runtime" / "bin" / "zcode.cmd",
        ]
    )
    return tuple(items)
