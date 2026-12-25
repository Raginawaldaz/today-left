"""Pi 官方 CLI 适配器：只启动本机 pi JSON 无头模式。"""

from __future__ import annotations

from pathlib import Path

from app.agent.cli_harness import CliHarness, decode_json_object, find_launch, home_and_npm_candidates
from app.agent.harness import MODE_PLAN, HarnessError, ProgressCallback, RunOptions, chosen_options

HARNESS_ID = "pi"
DISPLAY_NAME = "Pi"
CLI_NAMES = ("pi",)
JSON_MODE = "json"
INSTALL_HINT = "请安装 Pi CLI，然后在终端运行 pi 并完成 /login。"
MISSING_HINT = "未检测到官方 Pi CLI。"
LOGIN_HINT = "Pi 未登录或登录已失效，请在终端运行 pi 并完成 /login。"
FAIL_REASONS = {"error", "aborted"}


class PiCliHarness(CliHarness):
    """通过官方 pi CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Pi CLI，登录请在终端完成"
    empty_result = "Pi 返回为空"
    start_failed = "无法启动 Pi CLI"
    login_hint = LOGIN_HINT

    def __init__(self) -> None:
        super().__init__()
        self._json_failure = ""

    def resolve_launch(self) -> list[str] | None:
        """查找官方 pi 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装 JSON 无头调用参数；Plan 只读探索时追加 --plan。"""
        chosen = chosen_options(options)
        args = ["--mode", JSON_MODE]
        if chosen.model:
            args.extend(["--model", chosen.model])
        if chosen.effort:
            args.extend(["--thinking", chosen.effort])
        if chosen.mode == MODE_PLAN:
            args.append("--plan")
        args.append(prompt)
        return args

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 pi JSON 事件流。"""
        progress, tool_name, result, failure = parse_pi_line(line)
        if failure:
            self._json_failure = failure
        return progress, tool_name, result

    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
        options: RunOptions | None = None,
    ) -> str:
        """JSON 模式失败时进程仍可能退出 0，因此额外检查失败事件。"""
        self._json_failure = ""
        try:
            result = super().run(prompt, cwd, on_progress, timeout_s, options)
        except HarnessError:
            if self._json_failure:
                raise HarnessError(self._json_failure) from None
            raise
        if self._json_failure:
            raise HarnessError(self._json_failure)
        return result


def parse_pi_line(line: str) -> tuple[str, str, str, str]:
    """把一行 pi JSON 转成进度、工具名、最终结果和失败说明。"""
    raw = line.strip()
    if not raw:
        return "", "", "", ""
    payload = decode_json_object(line)
    if payload is None:
        return raw, "", "", ""
    event_type = str(payload.get("type") or "")
    if event_type == "message_update":
        return _parse_pi_update(payload.get("assistantMessageEvent"))
    if event_type == "message_end":
        return _parse_pi_message_end(payload.get("message"))
    if event_type == "tool_execution_start":
        return "", str(payload.get("toolName") or ""), "", ""
    if event_type == "agent_settled" and payload.get("aborted") is True:
        return "", "", "", "Pi 已中止"
    return "", "", "", ""


def _parse_pi_update(event: object) -> tuple[str, str, str, str]:
    if not isinstance(event, dict):
        return "", "", "", ""
    kind = str(event.get("type") or "")
    if kind == "text_delta":
        return str(event.get("delta") or ""), "", "", ""
    if kind == "toolcall_start":
        return "", str(event.get("toolName") or ""), "", ""
    if kind == "error":
        detail = str(event.get("error") or event.get("reason") or "Pi 调用失败")
        return "", "", "", detail
    return "", "", "", ""


def _parse_pi_message_end(message: object) -> tuple[str, str, str, str]:
    if not isinstance(message, dict):
        return "", "", "", ""
    if str(message.get("role") or "") != "assistant":
        return "", "", "", ""
    text = _pi_message_text(message.get("content"))
    reason = str(message.get("stopReason") or "")
    if reason in FAIL_REASONS:
        detail = str(message.get("errorMessage") or text or f"Pi {reason}")
        return "", "", "", detail
    return text, "", text, ""


def _pi_message_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    texts: list[str] = []
    for item in content:
        if isinstance(item, dict) and str(item.get("type") or "") == "text":
            texts.append(str(item.get("text") or ""))
    return "".join(texts).strip()


def _cli_candidates() -> tuple[Path, ...]:
    return home_and_npm_candidates(CLI_NAMES)
