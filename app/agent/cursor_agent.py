"""Cursor Agent 官方 CLI 适配器：启动版本目录里的 node 与脚本，不经过 cmd。"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from app.agent.cli_harness import OUTPUT_FORMAT, CliHarness, find_launch, find_node
from app.agent.harness import MODE_ASK, MODE_PLAN, RunOptions, chosen_options

HARNESS_ID = "cursor"
DISPLAY_NAME = "Cursor Agent"
CLI_NAMES = ("cursor-agent",)
WINDOWS_PLATFORM = "win32"
INSTALL_HINT = "请安装 Cursor Agent CLI，然后在终端运行 cursor-agent login。"
MISSING_HINT = "未检测到官方 Cursor Agent CLI。"
LOGIN_HINT = "Cursor Agent 未登录或登录已失效，请在终端运行 cursor-agent login。"
VERSION_DIR_RE = re.compile(r"^\d{4}\.\d{1,2}\.\d{1,2}(-\d{2}-\d{2}-\d{2})?-[a-f0-9]+$")
INSTALL_DIR_NAME = "cursor-agent"


class CursorAgentHarness(CliHarness):
    """通过官方 cursor-agent CLI 执行任务，不读取本地登录凭据。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = "已检测到 Cursor Agent CLI，登录请在终端完成"
    empty_result = "Cursor Agent 返回为空"
    start_failed = "无法启动 Cursor Agent CLI"
    login_hint = LOGIN_HINT

    def resolve_launch(self) -> list[str] | None:
        """优先启动版本目录里的 node.exe 与 index.js。"""
        bundled = _bundled_launch()
        if bundled:
            return bundled
        return find_launch(CLI_NAMES, _cli_candidates())

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数；信任当前工作目录，不加 --force。"""
        chosen = chosen_options(options)
        args = [
            "-p",
            "--output-format",
            OUTPUT_FORMAT,
            "--trust",
        ]
        if chosen.model:
            args.extend(["--model", chosen.model])
        if chosen.mode in {MODE_PLAN, MODE_ASK}:
            args.extend(["--mode", chosen.mode])
        args.append(prompt)
        return args


def _bundled_launch() -> list[str] | None:
    for root in _install_roots():
        launch = _launch_in_root(root)
        if launch:
            return launch
    return None


def _install_roots() -> tuple[Path, ...]:
    roots: list[Path] = []
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        roots.append(Path(local) / INSTALL_DIR_NAME)
    home = Path.home()
    roots.append(home / ".local" / "share" / INSTALL_DIR_NAME)
    which_root = _root_from_path()
    if which_root is not None:
        roots.append(which_root)
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root).lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(root)
    return tuple(unique)


def _root_from_path() -> Path | None:
    found = None
    for name in CLI_NAMES:
        candidate = shutil.which(name)
        if candidate:
            found = Path(candidate).resolve().parent
            break
    return found


def _launch_in_root(root: Path) -> list[str] | None:
    direct = _node_script(root)
    if direct:
        return direct
    latest = _latest_version_dir(root / "versions")
    if latest is None:
        return None
    return _node_script(latest)


def _latest_version_dir(versions: Path) -> Path | None:
    if not versions.is_dir():
        return None
    matched = [item for item in versions.iterdir() if item.is_dir() and VERSION_DIR_RE.match(item.name)]
    if not matched:
        return None
    matched.sort(key=_version_sort_key, reverse=True)
    return matched[0]


def _version_sort_key(path: Path) -> tuple[int, int, int, int, int, int]:
    parts = path.name.split("-")
    date_bits = parts[0].split(".")
    year, month, day = (int(date_bits[0]), int(date_bits[1]), int(date_bits[2]))
    hour = minute = second = 0
    if len(parts) >= 5 and parts[1].isdigit() and parts[2].isdigit() and parts[3].isdigit():
        hour, minute, second = int(parts[1]), int(parts[2]), int(parts[3])
    return (year, month, day, hour, minute, second)


def _node_script(directory: Path) -> list[str] | None:
    script = directory / "index.js"
    if not script.is_file():
        return None
    node = directory / "node.exe" if sys.platform == WINDOWS_PLATFORM else directory / "node"
    if node.is_file():
        return [str(node), str(script)]
    found = find_node(directory)
    if found is None:
        return None
    return [found, str(script)]


def _cli_candidates() -> tuple[Path, ...]:
    if sys.platform != WINDOWS_PLATFORM:
        return ()
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return ()
    root = Path(local) / INSTALL_DIR_NAME
    return (root / "cursor-agent.exe", root / "agent.exe")
