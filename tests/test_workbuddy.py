"""CodeBuddy 独立 CLI / 桌面端内置 CLI 探测、命令组装与 stream-json 解析。"""

from __future__ import annotations

import io
import os
from pathlib import Path

from app.agent.harness import HarnessError, HarnessLoginError, RunOptions
from app.agent.workbuddy import (
    CONSOLE_LOGIN_HINT,
    DesktopCli,
    WorkBuddyHarness,
    _read_lnk_target,
    _root_from_install_path,
    build_cli_command,
    find_desktop_cli,
    find_official_cli,
    parse_stream_line,
)


def test_build_cli_command_uses_headless_flags(tmp_path) -> None:
    cli = tmp_path / "codebuddy.exe"
    cli.write_bytes(b"")
    command = build_cli_command(str(cli), "做完这件事")
    assert command[0].endswith("codebuddy.exe")
    assert "-p" in command
    assert "做完这件事" in command
    assert "--output-format" in command
    assert "stream-json" in command
    assert "--permission-mode" in command
    assert "acceptEdits" in command
    named = WorkBuddyHarness().build_args("做完这件事", RunOptions(session_title="桌面报告"))
    assert "--name" in named
    assert "桌面报告" in named
    joined = " ".join(command).lower()
    assert "token" not in joined
    assert "cookie" not in joined
    assert "--serve" not in joined
    assert "--acp" not in joined
    assert "-y" not in command
    assert "--dangerously-skip-permissions" not in command
    assert "cmd.exe" not in joined


def test_workbuddy_command_adds_model_effort_and_plan() -> None:
    command = WorkBuddyHarness().build_args(
        "做完这件事",
        RunOptions(model="glm-5.1", effort="high", mode="plan"),
    )
    assert "--model" in command
    assert "glm-5.1" in command
    assert "--effort" in command
    assert "high" in command
    assert "plan" in command
    assert "acceptEdits" not in command
    assert "--dangerously-skip-permissions" not in command
    assert "bypassPermissions" not in command


def test_display_name_is_workbuddy() -> None:
    harness = WorkBuddyHarness()
    assert harness.harness_id == "workbuddy"
    assert harness.display_name == "WorkBuddy"
    info = harness.detect()
    assert info.display_name == "WorkBuddy"


def test_build_cli_command_keeps_multiline_prompt(tmp_path) -> None:
    cli = tmp_path / "codebuddy.exe"
    cli.write_bytes(b"")
    prompt = "第一行\n第二行 & dir"
    command = build_cli_command(str(cli), prompt)
    assert prompt in command
    assert command.count(prompt) == 1


def test_cmd_wrapper_is_not_started_through_cmd(tmp_path) -> None:
    script = tmp_path / "cli.js"
    script.write_text("console.log(1)", encoding="utf-8")
    node = tmp_path / "node.exe"
    node.write_bytes(b"")
    wrapper = tmp_path / "codebuddy.cmd"
    wrapper.write_text(
        f'@echo off\r\n"%dp0%\\node.exe" "%dp0%\\cli.js" %*\r\n',
        encoding="utf-8",
    )
    command = build_cli_command(str(wrapper), "第一行\n第二行")
    assert command[0] == str(node)
    assert command[1] == str(script)
    assert "第一行\n第二行" in command
    assert "cmd.exe" not in command


def test_parse_stream_line_reads_text_tool_and_result() -> None:
    text, tool, result = parse_stream_line(
        '{"type":"assistant","message":{"content":[{"type":"text","text":"先看文件"},{"type":"tool_use","name":"Read"}]}}'
    )
    assert text == "先看文件"
    assert tool == "Read"
    assert result == ""
    text, tool, result = parse_stream_line(
        '{"type":"result","subtype":"success","result":"已经改完"}'
    )
    assert result == "已经改完"


def _make_desktop_install(root: Path, version: str) -> tuple[Path, Path, Path]:
    app_dir = root / "versions" / version
    app_dir.mkdir(parents=True, exist_ok=True)
    runtime = app_dir / "WorkBuddy-app.exe"
    runtime.write_bytes(b"")
    script = (
        app_dir
        / "resources"
        / "app.asar.unpacked"
        / "cli"
        / "bin"
        / "codebuddy"
    )
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("#!/usr/bin/env node\n", encoding="utf-8")
    bundle = (
        app_dir
        / "resources"
        / "app.asar.unpacked"
        / "cli"
        / "dist"
        / "codebuddy-lite-wb.mjs"
    )
    bundle.parent.mkdir(parents=True, exist_ok=True)
    bundle.write_text("export {};\n", encoding="utf-8")
    return runtime, script, bundle


def test_desktop_cli_discovery_picks_latest_version(tmp_path, monkeypatch) -> None:
    root = tmp_path / "WorkBuddy"
    _make_desktop_install(root, "5.13.1")
    newest_runtime, newest_script, _bundle = _make_desktop_install(root, "5.14.3")
    _make_desktop_install(root, "5.9.9")
    monkeypatch.setattr(
        "app.agent.workbuddy._desktop_install_roots", lambda: (root,)
    )
    found = find_desktop_cli()
    assert found is not None
    assert found.version == "5.14.3"
    assert found.runtime == newest_runtime
    assert found.script == newest_script


def test_desktop_cli_discovery_skips_incomplete_versions(tmp_path, monkeypatch) -> None:
    root = tmp_path / "WorkBuddy"
    runtime, script, bundle = _make_desktop_install(root, "5.13.2")
    bundle.unlink()
    _make_desktop_install(root, "missing-bundle")
    monkeypatch.setattr(
        "app.agent.workbuddy._desktop_install_roots", lambda: (root,)
    )
    assert find_desktop_cli() is None
    assert runtime.is_file()
    assert script.is_file()


def test_standalone_cli_takes_priority_over_desktop(tmp_path, monkeypatch) -> None:
    cli = tmp_path / "codebuddy.exe"
    cli.write_bytes(b"")
    root = tmp_path / "WorkBuddy"
    _make_desktop_install(root, "5.13.2")
    monkeypatch.setattr("app.agent.cli_harness.shutil.which", lambda _name: None)
    monkeypatch.setattr(
        "app.agent.workbuddy._windows_cli_candidates", lambda: (cli,)
    )
    monkeypatch.setattr(
        "app.agent.workbuddy._desktop_install_roots", lambda: (root,)
    )
    harness = WorkBuddyHarness()
    assert harness.resolve_launch() == [str(cli)]
    assert harness.build_environment() is None
    assert harness.detect().note == "已检测到官方独立 CLI，登录请在终端完成"


def test_desktop_cli_launch_uses_electron_runtime_and_lite_bundle(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "WorkBuddy"
    runtime, script, _bundle = _make_desktop_install(root, "5.13.2")
    monkeypatch.setattr("app.agent.cli_harness.shutil.which", lambda _name: None)
    monkeypatch.setattr("app.agent.workbuddy._windows_cli_candidates", lambda: ())
    monkeypatch.setattr(
        "app.agent.workbuddy._desktop_install_roots", lambda: (root,)
    )
    monkeypatch.setenv("WORKBUDDY_AT_REST_ENCRYPTION", "fields")
    monkeypatch.setenv("EXISTING_MARKER", "keep-me")
    monkeypatch.setenv("_IPC_AUTH_TOKEN", "from-host")
    harness = WorkBuddyHarness()
    assert harness.resolve_launch() == [str(runtime), str(script)]
    env = harness.build_environment()
    assert env is not None
    assert env["ELECTRON_RUN_AS_NODE"] == "1"
    assert env["CODEBUDDY_FORCE_LITE_WB_BUNDLE"] == "1"
    assert env["CODEBUDDY_FORCE_HEADLESS_BUNDLE"] == "1"
    assert env["EXISTING_MARKER"] == "keep-me"
    inherited_token = next(key for key in env if key.lower() == "_ipc_auth_token")
    assert env[inherited_token] == "from-host"
    assert "WORKBUDDY_AT_REST_ENCRYPTION" not in env
    added_keys = [key for key, value in env.items() if os.environ.get(key) != value]
    joined_added = " ".join(added_keys).lower()
    assert "token" not in joined_added
    assert "cookie" not in joined_added
    info = harness.detect()
    assert info.available is True
    assert "桌面端" in info.note


def test_missing_desktop_cli_is_unavailable(tmp_path, monkeypatch) -> None:
    root = tmp_path / "WorkBuddy"
    root.mkdir()
    monkeypatch.setattr("app.agent.cli_harness.shutil.which", lambda _name: None)
    monkeypatch.setattr("app.agent.workbuddy._windows_cli_candidates", lambda: ())
    monkeypatch.setattr(
        "app.agent.workbuddy._desktop_install_roots", lambda: (root,)
    )
    harness = WorkBuddyHarness()
    info = harness.detect()
    assert info.available is False
    assert "桌面端" in info.note
    assert "npm install" in info.install_hint


def test_shortcut_target_extraction(tmp_path: Path) -> None:
    link = tmp_path / "WorkBuddy.lnk"
    target = r"D:\Apps\WorkBuddy\WorkBuddy.exe"
    link.write_bytes(b"\x00\x01" + target.encode("utf-16-le") + b"\x00\x00")
    assert _read_lnk_target(link) == target


def test_install_path_root_extraction(tmp_path) -> None:
    exe = tmp_path / "WorkBuddy.exe"
    exe.write_bytes(b"")
    assert _root_from_install_path(f'"{exe}",0') == tmp_path


def test_detect_does_not_read_credential_files(monkeypatch, tmp_path) -> None:
    opened: list[str] = []
    original_open = Path.open

    def tracking_open(self: Path, *args, **kwargs):
        opened.append(str(self))
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracking_open)
    monkeypatch.setattr("app.agent.cli_harness.shutil.which", lambda _name: None)
    monkeypatch.setattr("app.agent.workbuddy._windows_cli_candidates", lambda: ())
    monkeypatch.setattr("app.agent.workbuddy._desktop_install_roots", lambda: ())
    assert find_official_cli() is None
    assert not any(".codebuddy" in path.lower() for path in opened)
    cred = tmp_path / ".codebuddy" / "settings.json"
    cred.parent.mkdir()
    cred.write_text("{}", encoding="utf-8")
    assert find_official_cli() is None


class _FakeProc:
    def __init__(self) -> None:
        self.stdout = io.StringIO(
            '{"type":"result","subtype":"success","result":"已经完成"}\n'
        )
        self.stderr = io.StringIO("")
        self.returncode = 0
        self.pid = 42

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def poll(self) -> int:
        return 0

    def kill(self) -> None:
        return None


def test_run_starts_official_cli_without_secrets(monkeypatch, tmp_path) -> None:
    captured: dict = {}

    def fake_popen(**kwargs):
        captured.update(kwargs)
        return _FakeProc()

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness.resolve_launch",
        lambda self: ["C:/cli/codebuddy.exe"],
    )
    monkeypatch.setattr("app.agent.cli_harness.subprocess.Popen", fake_popen)
    harness = WorkBuddyHarness()
    result = harness.run("请完成任务", str(tmp_path), lambda _k, _t: None, 5)
    assert result == "已经完成"
    assert captured["shell"] is False
    command = captured["args"]
    assert command[0].endswith("codebuddy.exe")
    assert "-p" in command
    joined = " ".join(command).lower()
    assert "token" not in joined
    assert "cookie" not in joined
    assert captured.get("env") is None
    assert "cmd.exe" not in joined


def test_auth_result_is_reported_as_login_hint(monkeypatch, tmp_path) -> None:
    class _AuthFailProc(_FakeProc):
        def __init__(self) -> None:
            super().__init__()
            self.stdout = io.StringIO(
                '{"type":"result","subtype":"error_during_execution","is_error":true,'
                '"result":"Authentication required. Please use /login command to sign in to your account"}\n'
            )

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness.resolve_launch",
        lambda self: ["C:/cli/codebuddy.exe"],
    )
    monkeypatch.setattr(
        "app.agent.cli_harness.subprocess.Popen", lambda **_kwargs: _AuthFailProc()
    )
    harness = WorkBuddyHarness()
    try:
        harness.run("请完成任务", str(tmp_path), lambda _k, _t: None, 5)
    except HarnessLoginError as exc:
        assert exc.detail == harness.login_hint
    else:
        raise AssertionError("登录失败应转成登录错误")


def test_open_login_uses_browser_login_session(monkeypatch) -> None:
    captured: dict = {}

    class _FakeLogin:
        def __init__(self, command, env) -> None:
            captured["command"] = command
            captured["env"] = env
            self.detail = ""

        def run(self) -> str:
            return self.detail

        def cancel(self) -> None:
            captured["cancelled"] = True

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness.resolve_launch",
        lambda self: ["C:/cli/codebuddy.exe"],
    )
    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyBrowserLogin", _FakeLogin
    )
    harness = WorkBuddyHarness()
    harness.open_login()
    assert captured["command"] == ["C:/cli/codebuddy.exe"]
    assert captured["env"] is None

    class _FailingLogin(_FakeLogin):
        def __init__(self, command, env) -> None:
            super().__init__(command, env)
            self.detail = "登录失败"

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyBrowserLogin", _FailingLogin
    )
    try:
        WorkBuddyHarness().open_login()
    except HarnessError as exc:
        assert exc.detail == "登录失败"
    else:
        raise AssertionError("登录失败应抛出 HarnessError")


def test_cancel_login_calls_active_login(monkeypatch) -> None:
    captured: dict = {}

    class _FakeLogin:
        def __init__(self, command, env) -> None:
            captured["command"] = command

        def run(self) -> str:
            return ""

        def cancel(self) -> None:
            captured["cancelled"] = True

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness.resolve_launch",
        lambda self: ["C:/cli/codebuddy.exe"],
    )
    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyBrowserLogin", _FakeLogin
    )
    harness = WorkBuddyHarness()
    harness._login = _FakeLogin(["x"], None)  # type: ignore[assignment]
    harness.cancel_login()
    assert captured.get("cancelled") is True


def test_console_login_fallback_uses_new_console(tmp_path, monkeypatch) -> None:
    app_dir = tmp_path / "5.13.2"
    app_dir.mkdir(parents=True, exist_ok=True)
    runtime = app_dir / "WorkBuddy-app.exe"
    runtime.write_bytes(b"")
    script = app_dir / "resources" / "app.asar.unpacked" / "cli" / "bin" / "codebuddy"
    script.parent.mkdir(parents=True)
    script.write_text("#!/usr/bin/env node\n", encoding="utf-8")
    asar = app_dir / "resources" / "app.asar"
    asar.write_bytes(b"")
    desktop = DesktopCli(
        version="5.13.2", runtime=runtime, script=script, root=tmp_path
    )
    captured: dict = {}

    def fake_resolve(self):
        self._desktop = desktop
        self._launch_source = "desktop"
        return [str(runtime), str(script)]

    def fake_popen(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness.resolve_launch", fake_resolve
    )
    monkeypatch.setattr("app.agent.workbuddy.subprocess.Popen", fake_popen)
    monkeypatch.setattr(
        "app.agent.workbuddy.CREATE_NEW_CONSOLE", 0x10
    )
    harness = WorkBuddyHarness()
    assert harness._open_console_login() is True
    assert captured["creationflags"] == 0x10
    assert captured["shell"] is False
    assert captured["args"] == [str(runtime), str(asar / "cli" / "bin" / "codebuddy")]
    assert captured["env"]["ELECTRON_RUN_AS_NODE"] == "1"
    assert "CODEBUDDY_FORCE_LITE_WB_BUNDLE" not in captured["env"]
    assert "CODEBUDDY_FORCE_HEADLESS_BUNDLE" not in captured["env"]


def test_open_login_falls_back_to_console(monkeypatch) -> None:
    class _FakeLogin:
        def __init__(self, command, env) -> None:
            pass

        def run(self) -> str:
            return "无法获取 WorkBuddy 登录地址，请重试"

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness.resolve_launch",
        lambda self: ["C:/cli/codebuddy.exe"],
    )
    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyBrowserLogin", _FakeLogin
    )
    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness._open_console_login",
        lambda self: True,
    )
    try:
        WorkBuddyHarness().open_login()
    except HarnessError as exc:
        assert exc.detail == CONSOLE_LOGIN_HINT
    else:
        raise AssertionError("旧版登录接口不可用时应打开终端登录窗口")


def test_run_desktop_cli_passes_env(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    def fake_popen(**kwargs):
        captured.update(kwargs)
        return _FakeProc()

    desktop = DesktopCli(
        version="5.13.2",
        runtime=tmp_path / "WorkBuddy-app.exe",
        script=tmp_path / "cli" / "codebuddy",
        root=tmp_path,
    )
    monkeypatch.setattr(
        "app.agent.workbuddy.find_desktop_cli", lambda: desktop
    )

    def fake_resolve(self):
        self._desktop = desktop
        self._launch_source = "desktop"
        return [str(desktop.runtime), str(desktop.script)]

    monkeypatch.setattr(
        "app.agent.workbuddy.WorkBuddyHarness.resolve_launch", fake_resolve
    )
    monkeypatch.setattr("app.agent.cli_harness.subprocess.Popen", fake_popen)
    harness = WorkBuddyHarness()
    result = harness.run("请完成任务", str(tmp_path), lambda _k, _t: None, 5)
    assert result == "已经完成"
    assert captured["shell"] is False
    command = captured["args"]
    assert command[0] == str(desktop.runtime)
    assert command[1] == str(desktop.script)
    assert "-p" in command
    assert "请完成任务" in command
    assert captured["env"]["ELECTRON_RUN_AS_NODE"] == "1"
    assert captured["env"]["CODEBUDDY_FORCE_LITE_WB_BUNDLE"] == "1"
    joined = " ".join(command).lower()
    assert "cmd.exe" not in joined
