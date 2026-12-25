"""Qoder CN 官方 CLI 适配器：只启动本机 qodercn 无头模式。"""

from __future__ import annotations

from pathlib import Path

from app.agent.cli_harness import CliHarness, home_and_npm_candidates
from app.agent.harness import RunOptions
from app.agent.qoder_cli import find_qoder_launch, parse_qoder_line

HARNESS_ID = "qoder-cn"
DISPLAY_NAME = "Qoder CN"
CLI_NAMES = ("qodercn", "qoderclicn")
OUTPUT_FORMAT = "stream-json"
PERMISSION_MODE = "accept_edits"
INSTALL_HINT = "请安装 Qoder CN CLI，然后在终端运行 qodercn 并完成登录。"
MISSING_HINT = "未检测到官方 Qoder CN CLI。"
LOGIN_HINT = "Qoder CN CLI 未登录或登录已失效，请在终端运行 qodercn 并完成登录。"
IDE_DIR_MARKERS = (
    "\\programs\\qoder cn\\",
    "/programs/qoder cn/",
    "\\programs\\qodercn\\",
    "/programs/qodercn/",
)


class QoderCnCliHarness(CliHarness):
    """通过官方 qodercn 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Qoder CN CLI，登录请在终端完成"
    empty_result = "Qoder CN 返回为空"
    start_failed = "无法启动 Qoder CN CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """查找官方 qodercn 入口，跳过 Qoder CN IDE。"""
        return find_qoder_launch(CLI_NAMES, _cli_candidates(), _is_qoder_cn_ide)

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；允许改文件，不跳过权限检查。"""
        return [
            "-p",
            prompt,
            "--output-format",
            OUTPUT_FORMAT,
            "--permission-mode",
            PERMISSION_MODE,
        ]

    def parse_line(self, line: str) -> tuple[str, str, str]:
        """解析 qodercn stream-json 事件。"""
        return parse_qoder_line(line)


def _cli_candidates() -> tuple[Path, ...]:
    items = list(home_and_npm_candidates(CLI_NAMES))
    home = Path.home()
    native_dir = home / ".qoder-cn" / "bin" / "qoderclicn"
    items.extend(
        [
            native_dir / "qoderclicn.exe",
            native_dir / "qoderclicn",
        ]
    )
    return tuple(items)


def _is_qoder_cn_ide(path: str) -> bool:
    lowered = path.replace("/", "\\").lower()
    return any(marker.replace("/", "\\") in lowered for marker in IDE_DIR_MARKERS)
