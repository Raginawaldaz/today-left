"""CodeBuddy 官方 CLI 探测、命令组装与 stream-json 解析。"""

from __future__ import annotations

import io
from pathlib import Path

from app.agent.workbuddy import (
    WorkBuddyHarness,
    _is_bundled_cli,
    build_cli_command,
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
    joined = " ".join(command).lower()
    assert "token" not in joined
    assert "cookie" not in joined
    assert "--serve" not in joined
    assert "--acp" not in joined
    assert "-y" not in command
    assert "--dangerously-skip-permissions" not in command
    assert "cmd.exe" not in joined


def test_display_name_is_codebuddy() -> None:
    harness = WorkBuddyHarness()
    assert harness.harness_id == "workbuddy"
    assert harness.display_name == "CodeBuddy"
    info = harness.detect()
    assert info.display_name == "CodeBuddy"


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


def test_bundled_workbuddy_cli_is_rejected() -> None:
    assert _is_bundled_cli(
        r"C:\Users\me\AppData\Local\Programs\WorkBuddy\resources\app.asar.unpacked\cli\bin\codebuddy.exe"
    )
    assert not _is_bundled_cli(r"C:\Users\me\AppData\Roaming\npm\codebuddy.cmd")


def test_detect_does_not_read_credential_files(monkeypatch, tmp_path) -> None:
    opened: list[str] = []
    original_open = Path.open

    def tracking_open(self: Path, *args, **kwargs):
        opened.append(str(self))
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracking_open)
    monkeypatch.setattr("app.agent.cli_harness.shutil.which", lambda _name: None)
    monkeypatch.setattr("app.agent.workbuddy._windows_cli_candidates", lambda: ())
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
