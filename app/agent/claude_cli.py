"""Claude Code 官方 CLI 适配器：只启动本机 claude 无头模式。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app.agent.cli_harness import OUTPUT_FORMAT, CliHarness, find_launch
from app.agent.harness import MODE_PLAN, RunOptions, chosen_options
from app.agent.session_publish import reveal_claude_transcript, valid_session_id
from app.core.logging_setup import get_logger

HARNESS_ID = "claude"
DISPLAY_NAME = "Claude Code"
CLI_NAMES = ("claude",)
WINDOWS_PLATFORM = "win32"
PERMISSION_MODE = "acceptEdits"
PLAN_MODE = "plan"
CREATE_NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
OPEN_FAILED = "无法在 Claude Code 中打开这次会话"
INSTALL_HINT = "请安装 Claude Code CLI，然后在终端运行 claude 并完成登录。"
MISSING_HINT = "未检测到官方 Claude Code CLI。"
LOGIN_HINT = "Claude Code 未登录或登录已失效，请在终端运行 claude 并完成登录。"


class ClaudeCliHarness(CliHarness):
    """通过官方 claude CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Claude Code CLI，登录请在终端完成"
    empty_result = "Claude Code 返回为空"
    start_failed = "无法启动 Claude Code CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 claude 入口。"""
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；允许改文件，不跳过权限检查。"""
        chosen = chosen_options(options)
        mode = PLAN_MODE if chosen.mode == MODE_PLAN else PERMISSION_MODE
        args = [
            "-p",
            "--output-format",
            OUTPUT_FORMAT,
            "--verbose",
            "--permission-mode",
            mode,
        ]
        if chosen.model:
            args.extend(["--model", chosen.model])
        if chosen.effort:
            args.extend(["--effort", chosen.effort])
        title = chosen.session_title.strip()
        if title:
            args.extend(["--name", title])
        args.append(prompt)
        return args

    def session_roots(self) -> list[Path]:
        """Claude 会话写在用户目录下的 projects 里。"""
        return [Path.home() / ".claude" / "projects"]

    def supports_session_open(self) -> bool:
        """Claude Code 可用 --resume 打开指定会话。"""
        return True

    def publish_session(self, cwd: str, title: str) -> bool:
        """让这次无头会话出现在 Claude Code 的 /resume 列表。"""
        session_id = self.current_session_id()
        if not valid_session_id(session_id):
            return False
        return reveal_claude_transcript(Path.home(), session_id)

    def open_session(self, session_id: str, cwd: str) -> str:
        """新开可见控制台，续上指定 Claude 会话。"""
        if not valid_session_id(session_id):
            return OPEN_FAILED
        launch = self.resolve_launch()
        if launch is None:
            return self.missing_hint
        workdir = cwd if Path(cwd).is_dir() else str(Path.home())
        command = [*launch, "--resume", session_id]
        try:
            subprocess.Popen(
                command,
                cwd=workdir,
                shell=False,
                creationflags=CREATE_NEW_CONSOLE if sys.platform == WINDOWS_PLATFORM else 0,
            )
        except OSError:
            get_logger().error("claude_session_open_failed")
            return OPEN_FAILED
        return ""


def _cli_candidates() -> tuple[Path, ...]:
    home = Path.home()
    items: list[Path] = [
        home / ".local" / "bin" / "claude.exe",
        home / ".local" / "bin" / "claude",
    ]
    if sys.platform != WINDOWS_PLATFORM:
        return tuple(items)
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        npm_dir = Path(appdata) / "npm"
        items.extend(
            [
                npm_dir / "claude.cmd",
                npm_dir / "claude.exe",
                npm_dir / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe",
            ]
        )
    return tuple(items)
