"""GitHub Copilot 官方 CLI 适配器：只启动本机 copilot 无头模式。"""

from __future__ import annotations

from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import MODE_PLAN, RunOptions, chosen_options

HARNESS_ID = "copilot"
DISPLAY_NAME = "GitHub Copilot"
CLI_NAMES = ("copilot",)
OUTPUT_FORMAT = "json"
INSTALL_HINT = "请安装 GitHub Copilot CLI，然后在终端运行 copilot 并完成登录。"
MISSING_HINT = "未检测到官方 GitHub Copilot CLI。"
LOGIN_HINT = "GitHub Copilot 未登录或登录已失效，请在终端运行 copilot 并完成登录。"


class CopilotCliHarness(CliHarness):
    """通过官方 copilot CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 GitHub Copilot CLI，登录请在终端完成"
    empty_result = "GitHub Copilot 返回为空"
    start_failed = "无法启动 GitHub Copilot CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 copilot 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；不加 --yolo 或 --allow-all。"""
        chosen = chosen_options(options)
        args = ["-p", prompt, "--output-format", OUTPUT_FORMAT]
        if chosen.model:
            args.extend(["--model", chosen.model])
        if chosen.effort:
            args.extend(["--reasoning-effort", chosen.effort])
        if chosen.mode == MODE_PLAN:
            args.append("--plan")
        return args

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 copilot JSONL 事件。"""
        return parse_copilot_line(line)


def parse_copilot_line(line: str) -> tuple[str, str, str]:
    """把一行 copilot JSONL 转成进度、工具名和最终结果。"""
    raw = line.strip()
    if not raw:
        return "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", ""
    event_type = str(payload.get("type") or "")
    data = payload.get("data")
    body = data if isinstance(data, dict) else {}
    if event_type == "assistant.message_delta":
        return str(body.get("deltaContent") or ""), "", ""
    if event_type == "assistant.message":
        text = str(body.get("content") or "").strip()
        tool_name = _copilot_tool_from_requests(body.get("toolRequests"))
        return text, tool_name, text
    if event_type == "tool.execution_start":
        return "", str(body.get("toolName") or ""), ""
    if event_type == "session.error":
        text = str(body.get("message") or payload.get("message") or "").strip()
        return text, "", text
    return "", "", ""


def _copilot_tool_from_requests(requests: object) -> str:
    if not isinstance(requests, list) or not requests:
        return ""
    first = requests[0]
    if not isinstance(first, dict):
        return ""
    return str(first.get("name") or "")


def _cli_candidates() -> tuple[Path, ...]:
    return home_and_npm_candidates(CLI_NAMES)
