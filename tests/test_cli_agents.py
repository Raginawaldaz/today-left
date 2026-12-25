"""Claude、Cursor、Antigravity 适配器的命令组装与入口解析。"""

from __future__ import annotations

from app.services.agy_cli import AgyCliHarness, parse_agy_line
from app.services.claude_cli import ClaudeCliHarness
from app.services.cli_harness import resolve_cmd_wrapper, resolve_launch
from app.services.cursor_agent import CursorAgentHarness, _version_sort_key


def test_claude_command_keeps_prompt_and_skips_bypass() -> None:
    command = ClaudeCliHarness().build_args("第一行\n第二行")
    assert command[:5] == [
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
    ]
    assert "acceptEdits" in command
    assert command[-1] == "第一行\n第二行"
    assert "--dangerously-skip-permissions" not in command


def test_cursor_command_trusts_workspace_without_force() -> None:
    command = CursorAgentHarness().build_args("整理目录")
    assert "-p" in command
    assert "--output-format" in command
    assert "stream-json" in command
    assert "--trust" in command
    assert "--force" not in command
    assert "--yolo" not in command
    assert command[-1] == "整理目录"


def test_agy_command_uses_accept_edits() -> None:
    command = AgyCliHarness().build_args("第一行\n第二行")
    assert command[-1] == "-p=第一行\n第二行"
    assert "--output-format" in command
    assert "stream-json" in command
    assert "--mode" in command
    assert "accept-edits" in command
    assert "--dangerously-skip-permissions" not in command


def test_agy_stream_reads_delta_and_result() -> None:
    text, tool, result = parse_agy_line(
        '{"event":"step_update","step_update":{"step_type":"agent_response","text_delta":"pong"}}'
    )
    assert text == "pong"
    assert tool == ""
    assert result == ""
    text, tool, result = parse_agy_line(
        '{"event":"result","result":{"status":"SUCCESS","response":"pong\\n"}}'
    )
    assert result == "pong"


def test_resolve_launch_reads_exe_directly(tmp_path) -> None:
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"")
    assert resolve_launch(str(exe)) == [str(exe)]


def test_cmd_wrapper_without_real_entry_is_unavailable(tmp_path) -> None:
    wrapper = tmp_path / "claude.cmd"
    wrapper.write_text("@echo off\r\npowershell -File missing.ps1 %*\r\n", encoding="utf-8")
    assert resolve_cmd_wrapper(wrapper) is None
    assert resolve_launch(str(wrapper)) is None


def test_cursor_version_sort_prefers_newer_build(tmp_path) -> None:
    older = tmp_path / "2026.9.1-aaaaaaa"
    newer = tmp_path / "2026.10.22-27dcf5f"
    stamped = tmp_path / "2026.10.22-12-00-00-bbbbbbb"
    assert _version_sort_key(newer) > _version_sort_key(older)
    assert _version_sort_key(stamped) > _version_sort_key(newer)
