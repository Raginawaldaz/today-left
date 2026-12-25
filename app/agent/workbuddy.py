"""CodeBuddy CLI 适配器：优先官方独立 CLI，其次 WorkBuddy 桌面端内置无头内核。"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.agent.cli_harness import (
    OUTPUT_FORMAT,
    CliHarness,
    find_launch,
    parse_stream_line,
    resolve_launch,
)
from app.agent.session_publish import publish_workbuddy_session, valid_session_id
from app.core.logging_setup import get_logger
from app.agent.harness import (
    MODE_PLAN,
    HarnessError,
    HarnessLoginError,
    HarnessStartError,
    ProgressCallback,
    RunOptions,
    chosen_options,
)
from app.agent.workbuddy_login import (
    LOGIN_START_FAILED,
    LOGIN_URL_FAILED,
    WorkBuddyBrowserLogin,
)

HARNESS_ID = "workbuddy"
DISPLAY_NAME = "WorkBuddy"
CLI_NAMES = ("codebuddy", "cbc")
WINDOWS_PLATFORM = "win32"
PERMISSION_MODE = "acceptEdits"
PLAN_MODE = "plan"
INSTALL_HINT = (
    "请安装官方独立 CLI：npm install -g @tencent-ai/codebuddy-code，"
    "或安装 WorkBuddy 桌面端后直接使用其内置 CLI。"
)
LOGIN_HINT = "WorkBuddy 未登录或登录已失效，请重新提交任务，浏览器会自动打开登录页。"
CONSOLE_LOGIN_HINT = "已打开登录窗口，请在窗口中输入 /login 完成登录后重试。"
CREATE_NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
OPEN_FAILED = "无法在 WorkBuddy 中打开这次会话"
MISSING_HINT = "未检测到官方独立 CodeBuddy CLI 或 WorkBuddy 桌面端内置 CLI。"
READY_NOTE_STANDALONE = "已检测到官方独立 CLI，登录请在终端完成"
READY_NOTE_DESKTOP = "已检测到 WorkBuddy 桌面端内置 CLI"
DESKTOP_RUNTIME_NAME = "WorkBuddy-app.exe"
DESKTOP_CLI_BIN = Path("resources") / "app.asar.unpacked" / "cli" / "bin" / "codebuddy"
DESKTOP_LITE_BUNDLE = (
    Path("resources") / "app.asar.unpacked" / "cli" / "dist" / "codebuddy-lite-wb.mjs"
)
VERSIONS_DIR_NAME = "versions"
INSTALL_PRODUCT_NAMES = ("workbuddy", "codebuddy")
_EXE_PATH_RE = re.compile(r"([A-Za-z]:[\\/][^\"',\r\n]+?\.exe)", re.IGNORECASE)
_SHORTCUT_TARGET_RE = re.compile(
    r"([A-Za-z]:[\\/][^\x00-\x1f\"'<>|]{0,240}?WorkBuddy(?:-app)?\.exe)",
    re.IGNORECASE,
)
_SEMVER_RE = re.compile(r"^(\d+(?:\.\d+)*)")
_UNINSTALL_SUBKEYS = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
    r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
)

__all__ = [
    "DesktopCli",
    "WorkBuddyHarness",
    "build_cli_command",
    "find_desktop_cli",
    "find_official_cli",
    "parse_stream_line",
]


@dataclass(frozen=True)
class DesktopCli:
    """WorkBuddy 桌面端自带的无头 CLI 入口。"""

    version: str
    runtime: Path
    script: Path
    root: Path


class WorkBuddyHarness(CliHarness):
    """通过官方独立 codebuddy CLI 或桌面端内置 CLI 执行任务。"""

    harness_id = HARNESS_ID
    display_name = DISPLAY_NAME
    missing_hint = MISSING_HINT
    install_hint = INSTALL_HINT
    ready_note = READY_NOTE_STANDALONE
    empty_result = "CodeBuddy 返回为空"
    start_failed = "无法启动 CodeBuddy CLI"
    login_hint = LOGIN_HINT

    def __init__(self) -> None:
        super().__init__()
        self._desktop: DesktopCli | None = None
        self._launch_source = ""
        self._login_lock = threading.Lock()
        self._login: WorkBuddyBrowserLogin | None = None

    def resolve_launch(self) -> list[str] | None:
        """优先解析独立 CLI；找不到时回退到已安装桌面端的内置 CLI。"""
        standalone = find_launch(CLI_NAMES, _windows_cli_candidates())
        if standalone is not None:
            self._desktop = None
            self._launch_source = "standalone"
            return standalone
        desktop = find_desktop_cli()
        if desktop is None:
            self._desktop = None
            self._launch_source = ""
            return None
        self._desktop = desktop
        self._launch_source = "desktop"
        return [str(desktop.runtime), str(desktop.script)]

    def build_args(self, prompt: str, options: RunOptions | None = None) -> list[str]:
        """组装无头调用参数。"""
        chosen = chosen_options(options)
        mode = PLAN_MODE if chosen.mode == MODE_PLAN else PERMISSION_MODE
        args = [
            "-p",
            prompt,
            "--output-format",
            OUTPUT_FORMAT,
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
        return args

    def session_roots(self) -> list[Path]:
        """桌面端和独立 CLI 各自的会话目录都要扫。"""
        home = Path.home()
        return [home / ".codebuddy" / "projects", home / ".workbuddy" / "projects"]

    def supports_session_open(self) -> bool:
        """WorkBuddy 桌面端可用 workbuddy:// 打开指定会话。"""
        return True

    def publish_session(self, cwd: str, title: str) -> bool:
        """把这次会话登记进 WorkBuddy 桌面端列表。"""
        session_id = self.current_session_id()
        if not valid_session_id(session_id):
            return False
        return publish_workbuddy_session(Path.home(), cwd, session_id, title)

    def open_session(self, session_id: str, cwd: str) -> str:
        """用桌面端协议打开指定 WorkBuddy 会话。"""
        if sys.platform != WINDOWS_PLATFORM or not valid_session_id(session_id):
            return OPEN_FAILED
        try:
            os.startfile(f"workbuddy://chat/{session_id}")
        except OSError:
            get_logger().error("workbuddy_session_open_failed")
            return OPEN_FAILED
        return ""

    def build_environment(self) -> dict[str, str] | None:
        """桌面端内置 CLI 需要 Electron-as-node 与未打包的 lite-wb 内核。"""
        if self._desktop is None:
            return None
        env = dict(os.environ)
        env["ELECTRON_RUN_AS_NODE"] = "1"
        env["CODEBUDDY_FORCE_LITE_WB_BUNDLE"] = "1"
        env["CODEBUDDY_FORCE_HEADLESS_BUNDLE"] = "1"
        env.pop("WORKBUDDY_AT_REST_ENCRYPTION", None)
        return env

    def ready_message(self) -> str:
        if self._launch_source == "desktop":
            return READY_NOTE_DESKTOP
        return READY_NOTE_STANDALONE

    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
        options: RunOptions | None = None,
    ) -> str:
        """部分 CodeBuddy 版本登录失效时仍以 0 退出，这里转成登录错误。"""
        try:
            final = super().run(prompt, cwd, on_progress, timeout_s, options)
        except HarnessError as exc:
            if exc.detail == self.login_hint:
                raise HarnessLoginError(self.login_hint) from None
            raise
        lowered = final.lower()
        if any(
            marker in lowered
            for marker in (
                "authentication required",
                "please use /login",
                "please /login",
                "not logged in",
                "未登录",
                "请先登录",
            )
        ):
            raise HarnessLoginError(self.login_hint)
        return final

    def open_login(self) -> None:
        """启动一次性本地服务，用默认浏览器完成官方登录。"""
        launch = self.resolve_launch()
        if launch is None:
            raise HarnessStartError(self.missing_hint)
        session = WorkBuddyBrowserLogin(launch, self.build_environment())
        with self._login_lock:
            self._login = session
        try:
            detail = session.run()
        finally:
            with self._login_lock:
                if self._login is session:
                    self._login = None
        if not detail:
            return
        if detail in (LOGIN_START_FAILED, LOGIN_URL_FAILED) and self._open_console_login():
            raise HarnessError(CONSOLE_LOGIN_HINT)
        raise HarnessError(detail)

    def cancel_login(self) -> None:
        """中断当前浏览器登录流程。"""
        with self._login_lock:
            login = self._login
        if login is not None:
            login.cancel()

    def cancel(self) -> None:
        """取消当前任务，同时中断尚未完成的登录流程。"""
        self.cancel_login()
        super().cancel()

    def _open_console_login(self) -> bool:
        """旧版 CLI 不支持自动登录接口时，打开可见终端窗口。"""
        if sys.platform != WINDOWS_PLATFORM or not CREATE_NEW_CONSOLE:
            return False
        command, env = self._console_login_command()
        if command is None:
            return False
        kwargs: dict[str, Any] = {
            "args": command,
            "shell": False,
            "creationflags": CREATE_NEW_CONSOLE,
        }
        if env is not None:
            kwargs["env"] = env
        try:
            subprocess.Popen(**kwargs)
        except OSError:
            return False
        return True

    def _console_login_command(self) -> tuple[list[str] | None, dict[str, str] | None]:
        launch = self.resolve_launch()
        if launch is None:
            return None, None
        if self._desktop is None:
            return [*launch], self.build_environment()
        desktop = self._desktop
        app_dir = desktop.script.parents[4]
        asar = app_dir / "resources" / "app.asar"
        script = asar / "cli" / "bin" / "codebuddy"
        if not (desktop.runtime.is_file() and asar.is_file()):
            return None, None
        env = dict(os.environ)
        env["ELECTRON_RUN_AS_NODE"] = "1"
        env.pop("CODEBUDDY_FORCE_LITE_WB_BUNDLE", None)
        env.pop("CODEBUDDY_FORCE_HEADLESS_BUNDLE", None)
        env.pop("WORKBUDDY_AT_REST_ENCRYPTION", None)
        return [str(desktop.runtime), str(script)], env


def find_official_cli() -> str | None:
    """查找可用的 CodeBuddy CLI 入口（独立 CLI 优先，其次桌面端内置 CLI）。"""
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


def find_desktop_cli() -> DesktopCli | None:
    """查找本机 WorkBuddy 桌面端自带的最新可用无头 CLI。"""
    if sys.platform != WINDOWS_PLATFORM:
        return None
    candidates: list[DesktopCli] = []
    seen_roots: set[str] = set()
    for root in _desktop_install_roots():
        key = str(root).lower()
        if key in seen_roots:
            continue
        seen_roots.add(key)
        candidates.extend(_desktop_cli_candidates_from_root(root))
    if not candidates:
        return None
    return max(candidates, key=lambda item: _version_key(item.version))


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


def _desktop_install_roots() -> tuple[Path, ...]:
    items: list[Path] = []
    items.extend(_registry_install_roots())
    items.extend(_shortcut_install_roots())
    items.extend(_default_install_roots())
    return tuple(items)


def _default_install_roots() -> list[Path]:
    if sys.platform != WINDOWS_PLATFORM:
        return []
    items: list[Path] = []
    env_dirs = (
        os.environ.get("LOCALAPPDATA", ""),
        os.environ.get("PROGRAMFILES", ""),
        os.environ.get("PROGRAMFILES(X86)", ""),
    )
    local = os.environ.get("LOCALAPPDATA", "")
    for base in env_dirs:
        if not base:
            continue
        for product in ("WorkBuddy", "CodeBuddy"):
            items.append(Path(base) / product)
            if base == local:
                items.append(Path(base) / "Programs" / product)
    items.append(Path.home() / "WorkBuddy")
    return items


def _registry_install_roots() -> list[Path]:
    if sys.platform != WINDOWS_PLATFORM:
        return []
    try:
        import winreg
    except ImportError:
        return []
    roots: list[Path] = []
    views = []
    for flag in (
        getattr(winreg, "KEY_WOW64_64KEY", 0),
        getattr(winreg, "KEY_WOW64_32KEY", 0),
        0,
    ):
        if flag not in views:
            views.append(flag)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in _UNINSTALL_SUBKEYS:
            for view in views:
                try:
                    with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | view) as key:
                        count = winreg.QueryInfoKey(key)[0]
                        for index in range(count):
                            try:
                                entry_name = winreg.EnumKey(key, index)
                            except OSError:
                                continue
                            values = _registry_entry_values(
                                winreg, hive, f"{subkey}\\{entry_name}", view
                            )
                            if values is None:
                                continue
                            roots.extend(values)
                except OSError:
                    continue
    return roots


def _registry_entry_values(
    winreg_module: Any,
    hive: Any,
    subkey: str,
    view: int,
) -> list[Path] | None:
    try:
        with winreg_module.OpenKey(hive, subkey, 0, winreg_module.KEY_READ | view) as entry:
            display_name = _registry_string(winreg_module, entry, "DisplayName")
            lowered = display_name.lower()
            if not lowered or not any(
                marker in lowered for marker in INSTALL_PRODUCT_NAMES
            ):
                return None
            candidates: list[Path] = []
            for value_name in ("InstallLocation", "DisplayIcon", "UninstallString"):
                raw = _registry_string(winreg_module, entry, value_name)
                if not raw:
                    continue
                if value_name == "InstallLocation":
                    root = _directory_root(raw)
                else:
                    root = _root_from_install_path(raw)
                if root is not None and root not in candidates:
                    candidates.append(root)
            return candidates
    except OSError:
        return None


def _registry_string(winreg_module: Any, key: Any, name: str) -> str:
    try:
        value, _kind = winreg_module.QueryValueEx(key, name)
    except OSError:
        return ""
    return value.strip() if isinstance(value, str) else ""


def _shortcut_install_roots() -> list[Path]:
    if sys.platform != WINDOWS_PLATFORM:
        return []
    directories: list[Path] = [Path.home() / "Desktop"]
    for env_name, suffix in (
        ("PUBLIC", Path("Desktop")),
        ("APPDATA", Path("Microsoft") / "Windows" / "Start Menu" / "Programs"),
        ("PROGRAMDATA", Path("Microsoft") / "Windows" / "Start Menu" / "Programs"),
    ):
        base = os.environ.get(env_name, "")
        if base:
            directories.append(Path(base) / suffix)
    roots: list[Path] = []
    seen: set[str] = set()
    for directory in directories:
        if not directory.is_dir():
            continue
        key = str(directory).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            links = list(directory.rglob("*.lnk"))
        except OSError:
            continue
        for link in links:
            lowered = link.name.lower()
            if not any(marker in lowered for marker in INSTALL_PRODUCT_NAMES):
                continue
            target = _read_lnk_target(link)
            if not target:
                continue
            root = _root_from_install_path(target)
            if root is not None:
                roots.append(root)
    return roots


def _read_lnk_target(link: Path) -> str | None:
    try:
        raw = link.read_bytes()
    except OSError:
        return None
    for encoding in ("utf-16-le", "latin-1"):
        text = raw.decode(encoding, errors="ignore")
        match = _SHORTCUT_TARGET_RE.search(text)
        if match:
            return match.group(1)
    return None


def _directory_root(raw: str) -> Path | None:
    cleaned = raw.strip().strip('"')
    if not cleaned:
        return None
    path = Path(cleaned)
    return path if path.is_dir() else None


def _root_from_install_path(raw: str) -> Path | None:
    text = raw.strip()
    if not text:
        return None
    match = _EXE_PATH_RE.search(text)
    candidate = match.group(1) if match else text.strip('"').split(",")[0].strip('"')
    path = Path(candidate)
    if path.suffix.lower() != ".exe":
        return _directory_root(candidate)
    for parent in (path.parent, *path.parents):
        if parent.name.lower() in INSTALL_PRODUCT_NAMES:
            return parent
        if (parent / VERSIONS_DIR_NAME).is_dir():
            return parent
    return path.parent


def _desktop_cli_candidates_from_root(root: Path) -> list[DesktopCli]:
    if not root.is_dir():
        return []
    versions_dir = root / VERSIONS_DIR_NAME
    app_dirs: list[tuple[str, Path]] = []
    if versions_dir.is_dir():
        try:
            children = list(versions_dir.iterdir())
        except OSError:
            return []
        for child in children:
            if not child.is_dir():
                continue
            version = _parse_version(child.name)
            if version is not None:
                app_dirs.append((version, child))
    else:
        app_dirs.append(("0", root))
    candidates: list[DesktopCli] = []
    for version, app_dir in app_dirs:
        runtime = app_dir / DESKTOP_RUNTIME_NAME
        script = app_dir / DESKTOP_CLI_BIN
        bundle = app_dir / DESKTOP_LITE_BUNDLE
        if not (runtime.is_file() and script.is_file() and bundle.is_file()):
            continue
        candidates.append(
            DesktopCli(version=version, runtime=runtime, script=script, root=root)
        )
    return candidates


def _parse_version(name: str) -> str | None:
    match = _SEMVER_RE.match(name)
    return match.group(1) if match else None


def _version_key(version: str) -> tuple[int, ...]:
    parsed = _parse_version(version)
    if parsed is None:
        return ()
    return tuple(int(part) for part in parsed.split("."))
