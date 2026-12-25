"""Gemini CLI 官方适配器：只启动本机 gemini 无头模式。"""

from __future__ import annotations

from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import RunOptions

HARNESS_ID = "gemini"
DISPLAY_NAME = "Gemini CLI"
CLI_NAMES = ("gemini",)
OUTPUT_FORMAT = "stream-json"
INSTALL_HINT = "请安装 Gemini CLI，然后在终端运行 gemini 并完成登录。"
MISSING_HINT = "未检测到官方 Gemini CLI。"
LOGIN_HINT = "Gemini CLI 未登录或登录已失效，请在终端运行 gemini 并完成登录。"


class GeminiCliHarness(CliHarness):
    """通过官方 gemini CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Gemini CLI，登录请在终端完成"
    empty_result = "Gemini CLI 返回为空"
    start_failed = "无法启动 Gemini CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 gemini 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；不加 --yolo。"""
        return ["-p", prompt, "--output-format", OUTPUT_FORMAT]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 gemini stream-json 事件。"""
        return parse_gemini_line(line)


def parse_gemini_line(line: str) -> tuple[str, str, str]:
    """把一行 gemini stream-json 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    if event_type == "message" and str(payload.get("role") or "") == "assistant":
        return str(payload.get("content") or ""), "", ""
    if event_type == "tool_use":
        return "", str(payload.get("tool_name") or payload.get("name") or ""), ""
    if event_type == "result":
        text = str(payload.get("response") or payload.get("result") or "").strip()
        status = str(payload.get("status") or "")
        if status and status.lower() not in {"success", "ok"}:
            detail = text or status
            return detail, "", detail
        return text, "", text
    if event_type == "error":
        text = str(payload.get("message") or payload.get("error") or "").strip()
        return text, "", text
    return "", "", ""


def _cli_candidates() -> tuple[Path, ...]:
    return home_and_npm_candidates(CLI_NAMES)
