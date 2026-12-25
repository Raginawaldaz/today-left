"""WorkBuddy 官方独立 CLI 适配器：只启动未修改的 codebuddy 无头模式。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.services.cli_harness import (
    OUTPUT_FORMAT,
    CliHarness,
    find_launch,
    parse_stream_line,
    resolve_launch,
)

HARNESS_ID = "workbuddy"
DISPLAY_NAME = "WorkBuddy"
CLI_NAMES = ("codebuddy", "cbc")
WINDOWS_PLATFORM = "win32"
PERMISSION_MODE = "acceptEdits"
INSTALL_HINT = (
    "请安装官方独立 CLI：npm install -g @tencent-ai/codebuddy-code，"
    "然后在终端运行 codebuddy 并输入 /login。"
)
LOGIN_HINT = "WorkBuddy CLI 未登录或登录已失效，请在终端运行 codebuddy 并输入 /login。"
MISSING_HINT = "未检测到官方独立 WorkBuddy CLI。"
BUNDLED_MARKERS = ("workbuddy", "app.asar.unpacked")

__all__ = [
    "WorkBuddyHarness",
    "build_cli_command",
    "find_official_cli",
    "parse_stream_line",
]


class WorkBuddyHarness(CliHarness):
    """通过官方 codebuddy CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到官方独立 CLI，登录请在终端完成"
    empty_result = "WorkBuddy 返回为空"
    start_failed = "无法启动 WorkBuddy CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方独立 CLI，跳过 WorkBuddy 桌面端捆绑路径。"""
        launch = find_launch(CLI_NAMES, _windows_cli_candidates())
        if launch is None:
            return None
        if _is_bundled_cli(launch[-1]):
            return None
        return launch

    def build_args(self, prompt: str) -> list[str]:
        """组装无头调用参数。"""
        return [
            "-p",
            prompt,
            "--output-format",
            OUTPUT_FORMAT,
            "--permission-mode",
            PERMISSION_MODE,
        ]


def find_official_cli() -> str | None:
    """查找官方独立 CLI，跳过 WorkBuddy 桌面端捆绑路径。"""
    launch = WorkBuddyHarness().resolve_launch()
    if launch is None:
        return None
    return launch[0]


def build_cli_command(cli_path: str, prompt: str) -> list[str]:
    """组装无头调用参数；解析不出真实入口时返回空列表，不经过 cmd.exe。"""
    launch = resolve_launch(cli_path)
    if launch is None:
        return []
    return [*launch, *WorkBuddyHarness().build_args(prompt)]


def _windows_cli_candidates() -> tuple[Path, ...]:
    if sys.platform != WINDOWS_PLATFORM:
        return ()
    appdata = os.environ.get("APPDATA", "")
    local = os.environ.get("LOCALAPPDATA", "")
    home = Path.home()
    items: list[Path] = []
    if appdata:
        npm_dir = Path(appdata) / "npm"
        items.extend(npm_dir / f"{name}.cmd" for name in CLI_NAMES)
        items.extend(npm_dir / f"{name}.exe" for name in CLI_NAMES)
    if local:
        bin_dir = Path(local) / "codebuddy" / "bin"
        items.extend(bin_dir / f"{name}.exe" for name in CLI_NAMES)
        items.extend(bin_dir / name for name in CLI_NAMES)
    items.append(home / ".local" / "bin" / "codebuddy")
    return tuple(items)


def _is_bundled_cli(path: str) -> bool:
    lowered = path.replace("/", "\\").lower()
    return all(marker in lowered for marker in BUNDLED_MARKERS) or (
        "\\workbuddy\\" in lowered and "\\cli\\" in lowered
    )
