"""已接入官方 CLI 适配器的命令组装、入口解析与 JSONL 解析。"""

from __future__ import annotations

import io

from app.agent.agy_cli import AgyCliHarness, parse_agy_line
from app.agent.claude_cli import ClaudeCliHarness
from app.agent.cli_harness import parse_stream_line, resolve_cmd_wrapper, resolve_launch
from app.agent.codex_cli import CodexCliHarness, parse_codex_line
from app.agent.copilot_cli import CopilotCliHarness, parse_copilot_line
from app.agent.cursor_agent import CursorAgentHarness, _version_sort_key
from app.agent.dsh_cli import DshCliHarness, parse_dsh_line
from app.agent.gemini_cli import GeminiCliHarness, parse_gemini_line
from app.agent.grok_cli import GrokCliHarness, _is_cursor_wrapper, parse_grok_line
from app.agent.harness import HarnessError, RunOptions
from app.agent.kimi_cli import KimiCliHarness, parse_kimi_line
from app.agent.minimax_cli import MiniMaxCliHarness, parse_minimax_line
from app.agent.muse_cli import MuseCliHarness, find_muse_native, parse_muse_line
from app.agent.opencode_cli import OpencodeCliHarness, parse_opencode_line
from app.agent.pi_cli import PiCliHarness, parse_pi_line
from app.agent.qoder_cli import QoderCliHarness, _is_qoder_ide, parse_qoder_line
from app.agent.qoder_cn_cli import QoderCnCliHarness
from app.agent.registry import registered_harnesses, set_harnesses_for_tests
from app.agent.session_publish import session_id_from_line
from app.agent.trae_cli import TraeCliHarness, _is_rejected_trae, parse_trae_line
from app.agent.workbuddy import WorkBuddyHarness
from app.agent.zcode_cli import ZcodeCliHarness, parse_zcode_line

SKIP_FLAGS = (
    "--dangerously-skip-permissions",
    "--yolo",
    "--force",
    "--always-approve",
    "--allow-all",
    "--permission-mode=bypassPermissions",
)
MULTILINE_PROMPT = "第一行\n第二行"


def _assert_safe_command(command: list[str], prompt: str) -> None:
    joined = " ".join(command)
    assert prompt in command
    assert command.count(prompt) == 1
    for flag in SKIP_FLAGS:
        assert flag not in command
    assert "--permission" not in command or "full" not in command
    assert "danger-full-access" not in joined
    assert "yolo" not in joined.lower()
    assert "cmd.exe" not in joined.lower()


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


def test_claude_command_adds_model_effort_and_plan() -> None:
    command = ClaudeCliHarness().build_args(
        "整理目录",
        RunOptions(model="sonnet", effort="high", mode="plan"),
    )
    assert "--model" in command
    assert "sonnet" in command
    assert "--effort" in command
    assert "high" in command
    assert "plan" in command
    assert "acceptEdits" not in command
    assert "--dangerously-skip-permissions" not in command
    assert "bypassPermissions" not in command


def test_claude_command_adds_session_name() -> None:
    command = ClaudeCliHarness().build_args(
        "整理目录",
        RunOptions(session_title="修首页"),
    )
    assert "--name" in command
    assert "修首页" in command
    assert command[-1] == "整理目录"


def test_stream_line_exposes_session_id() -> None:
    line = '{"type":"system","subtype":"init","session_id":"47676ff2-cc0d-4228-b281-44d8f94c351f"}'
    assert session_id_from_line(line) == "47676ff2-cc0d-4228-b281-44d8f94c351f"
    text, tool, result = parse_stream_line(line)
    assert text == ""
    assert tool == ""
    assert result == ""


def test_cursor_command_trusts_workspace_without_force() -> None:
    command = CursorAgentHarness().build_args("整理目录")
    assert "-p" in command
    assert "--output-format" in command
    assert "stream-json" in command
    assert "--trust" in command
    assert "--force" not in command
    assert "--yolo" not in command
    assert command[-1] == "整理目录"
    assert "--model" not in command
    assert "--mode" not in command


def test_cursor_command_adds_model_and_ask_mode() -> None:
    command = CursorAgentHarness().build_args(
        "整理目录",
        RunOptions(model="composer-2.5", mode="ask"),
    )
    assert "--model" in command
    assert "composer-2.5" in command
    assert "--mode" in command
    assert "ask" in command
    assert "--force" not in command
    assert "--yolo" not in command


def test_agy_command_uses_accept_edits() -> None:
    command = AgyCliHarness().build_args("第一行\n第二行")
    assert command[-1] == "-p=第一行\n第二行"
    assert "--output-format" in command
    assert "stream-json" in command
    assert "--mode" in command
    assert "accept-edits" in command
    assert "--dangerously-skip-permissions" not in command


def test_agy_command_adds_model_effort_and_plan() -> None:
    command = AgyCliHarness().build_args(
        "整理目录",
        RunOptions(model="gemini-helium-high", effort="low", mode="plan"),
    )
    assert "plan" in command
    assert "accept-edits" not in command
    assert "--model" in command
    assert "gemini-helium-high" in command
    assert "--effort" in command
    assert "low" in command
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


def test_new_harness_commands_keep_prompt_without_skip_flags() -> None:
    cases = [
        PiCliHarness().build_args(MULTILINE_PROMPT),
        DshCliHarness().build_args(MULTILINE_PROMPT),
        KimiCliHarness().build_args(MULTILINE_PROMPT),
        MiniMaxCliHarness().build_args(MULTILINE_PROMPT),
        CodexCliHarness().build_args(MULTILINE_PROMPT),
        GrokCliHarness().build_args(MULTILINE_PROMPT),
        MuseCliHarness().build_args(MULTILINE_PROMPT),
        ZcodeCliHarness().build_args(MULTILINE_PROMPT),
        CopilotCliHarness().build_args(MULTILINE_PROMPT),
        GeminiCliHarness().build_args(MULTILINE_PROMPT),
        QoderCliHarness().build_args(MULTILINE_PROMPT),
        QoderCnCliHarness().build_args(MULTILINE_PROMPT),
        TraeCliHarness().build_args(MULTILINE_PROMPT),
        OpencodeCliHarness().build_args(MULTILINE_PROMPT),
    ]
    for command in cases:
        _assert_safe_command(command, MULTILINE_PROMPT)


def test_pi_command_uses_json_mode() -> None:
    command = PiCliHarness().build_args("检查仓库")
    assert command == ["--mode", "json", "检查仓库"]


def test_pi_command_adds_model_thinking_and_plan() -> None:
    command = PiCliHarness().build_args(
        "检查仓库",
        RunOptions(model="openai/gpt-4o", effort="high", mode="plan"),
    )
    assert command[:2] == ["--mode", "json"]
    assert "--model" in command
    assert "openai/gpt-4o" in command
    assert "--thinking" in command
    assert "high" in command
    assert "--plan" in command
    assert command[-1] == "检查仓库"


def test_dsh_command_uses_headless_workspace_write() -> None:
    command = DshCliHarness().build_args("跑测试")
    assert command[:6] == [
        "--profile",
        "headless",
        "--json",
        "--permission-mode",
        "workspace-write",
        "跑测试",
    ]


def test_kimi_command_uses_print_stream_json() -> None:
    command = KimiCliHarness().build_args("总结")
    assert command == ["-p", "总结", "--output-format", "stream-json"]
    assert "--auto" not in command


def test_minimax_command_uses_smart_permission() -> None:
    command = MiniMaxCliHarness().build_args("修测试")
    assert command[:5] == ["exec", "--output-format", "stream-json", "--permission", "smart"]
    assert command[-1] == "修测试"


def test_codex_command_uses_workspace_write_sandbox() -> None:
    command = CodexCliHarness().build_args("看结构")
    assert command == ["exec", "--json", "--sandbox", "workspace-write", "看结构"]


def test_grok_command_uses_accept_edits() -> None:
    command = GrokCliHarness().build_args("解释代码")
    assert command == [
        "-p",
        "解释代码",
        "--output-format",
        "streaming-json",
        "--permission-mode",
        "acceptEdits",
    ]


def test_muse_command_uses_exec_json() -> None:
    command = MuseCliHarness().build_args("改 changelog")
    assert command == ["exec", "--json", "改 changelog"]
    assert "--disable-approval" not in command


def test_zcode_command_uses_edit_mode() -> None:
    command = ZcodeCliHarness().build_args("只回一句")
    assert command == [
        "--prompt",
        "只回一句",
        "--mode",
        "edit",
        "--output-format",
        "stream-json",
    ]


def test_copilot_and_gemini_commands_use_print_json() -> None:
    assert CopilotCliHarness().build_args("解释") == ["-p", "解释", "--output-format", "json"]


def test_copilot_command_adds_model_effort_and_plan() -> None:
    command = CopilotCliHarness().build_args(
        "解释",
        RunOptions(model="auto", effort="medium", mode="plan"),
    )
    assert "--model" in command
    assert "auto" in command
    assert "--reasoning-effort" in command
    assert "medium" in command
    assert "--plan" in command
    assert "--yolo" not in command
    assert "--allow-all" not in command
    assert GeminiCliHarness().build_args("解释") == [
        "-p",
        "解释",
        "--output-format",
        "stream-json",
    ]


def test_parse_pi_stream() -> None:
    text, tool, result, failure = parse_pi_line(
        '{"type":"message_update","assistantMessageEvent":{"type":"text_delta","delta":"Hello"}}'
    )
    assert text == "Hello"
    assert tool == ""
    assert failure == ""
    text, tool, result, failure = parse_pi_line(
        '{"type":"tool_execution_start","toolName":"bash"}'
    )
    assert tool == "bash"
    text, tool, result, failure = parse_pi_line(
        '{"type":"message_end","message":{"role":"assistant","content":[{"type":"text","text":"done"}],"stopReason":"stop"}}'
    )
    assert result == "done"
    text, tool, result, failure = parse_pi_line(
        '{"type":"message_end","message":{"role":"assistant","content":[],"stopReason":"error","errorMessage":"boom"}}'
    )
    assert failure == "boom"


def test_parse_dsh_and_kimi_streams() -> None:
    text, tool, result = parse_dsh_line('{"type":"text","text":"先看文件"}')
    assert text == "先看文件"
    text, tool, result = parse_dsh_line('{"type":"tool_call","tool":"bash"}')
    assert tool == "bash"
    text, tool, result = parse_dsh_line('{"type":"final","text":"完成"}')
    assert result == "完成"
    text, tool, result = parse_kimi_line(
        '{"role":"assistant","content":"先读文件","tool_calls":[{"function":{"name":"Read"}}]}'
    )
    assert text == "先读文件"
    assert tool == "Read"
    assert result == "先读文件"


def test_parse_minimax_and_codex_streams() -> None:
    text, tool, result = parse_minimax_line(
        '{"type":"item.updated","item":{"type":"agent_message","contentDelta":"正在"}}'
    )
    assert text == "正在"
    text, tool, result = parse_minimax_line(
        '{"type":"item.completed","item":{"type":"tool_call","name":"Shell"}}'
    )
    assert tool == "Shell"
    text, tool, result = parse_minimax_line(
        '{"type":"exec.completed","result":{"output":"修好了","status":"succeeded"}}'
    )
    assert result == "修好了"
    text, tool, result = parse_codex_line(
        '{"type":"item.started","item":{"type":"command_execution","command":"ls"}}'
    )
    assert tool == "ls"
    text, tool, result = parse_codex_line(
        '{"type":"item.completed","item":{"type":"agent_message","text":"结构如下"}}'
    )
    assert result == "结构如下"


def test_parse_grok_muse_zcode_streams() -> None:
    text, tool, result = parse_grok_line('{"type":"text","data":"摘要"}')
    assert text == "摘要"
    text, tool, result = parse_grok_line('{"type":"tool_call","toolName":"read_file"}')
    assert tool == "read_file"
    text, tool, result = parse_muse_line(
        '{"payload_type":"run.output.delta","payload":{"text":"Read "}}'
    )
    assert text == "Read "
    text, tool, result = parse_muse_line(
        '{"payload_type":"tool.result","payload":{"correlation_facts":{"tool_name":"bash"}}}'
    )
    assert tool == "bash"
    text, tool, result = parse_muse_line(
        '{"payload_type":"run.terminal.completed","payload":{"text":"done","terminal":"completed"}}'
    )
    assert result == "done"
    text, tool, result = parse_zcode_line('{"type":"result","response":"ready"}')
    assert result == "ready"


def test_parse_copilot_and_gemini_streams() -> None:
    text, tool, result = parse_copilot_line(
        '{"type":"assistant.message","data":{"content":"Copilot 完成","toolRequests":[]}}'
    )
    assert result == "Copilot 完成"
    text, tool, result = parse_copilot_line(
        '{"type":"tool.execution_start","data":{"toolName":"shell"}}'
    )
    assert tool == "shell"
    text, tool, result = parse_gemini_line(
        '{"type":"message","role":"assistant","content":"你好"}'
    )
    assert text == "你好"
    text, tool, result = parse_gemini_line('{"type":"tool_use","tool_name":"Bash"}')
    assert tool == "Bash"
    text, tool, result = parse_gemini_line(
        '{"type":"result","status":"success","response":"好了"}'
    )
    assert result == "好了"


def test_qoder_commands_use_accept_edits() -> None:
    expected = [
        "-p",
        "解释",
        "--output-format",
        "stream-json",
        "--permission-mode",
        "accept_edits",
    ]
    assert QoderCliHarness().build_args("解释") == expected
    assert QoderCnCliHarness().build_args("解释") == expected


def test_trae_command_uses_workspace_write_sandbox() -> None:
    command = TraeCliHarness().build_args("看结构")
    assert command == ["exec", "--json", "--sandbox", "workspace-write", "看结构"]
    assert "--skip-git-repo-check" not in command


def test_opencode_command_uses_json_run() -> None:
    assert OpencodeCliHarness().build_args("看结构") == ["run", "--format", "json", "看结构"]


def test_opencode_command_adds_model_and_plan() -> None:
    command = OpencodeCliHarness().build_args(
        "看结构",
        RunOptions(model="anthropic/claude-sonnet-4", mode="plan"),
    )
    assert command == [
        "run",
        "--format",
        "json",
        "--model",
        "anthropic/claude-sonnet-4",
        "--agent",
        "plan",
        "看结构",
    ]
    assert "--dangerously-skip-permissions" not in command


def test_parse_opencode_stream() -> None:
    text, tool, result, failure = parse_opencode_line(
        '{"type":"text","sessionID":"ses_1","part":{"type":"text","text":"结构如下"}}'
    )
    assert text == "结构如下"
    assert result == "结构如下"
    assert failure == ""
    text, tool, result, failure = parse_opencode_line(
        '{"type":"tool_use","part":{"type":"tool","tool":"bash","state":{"status":"completed"}}}'
    )
    assert tool == "bash"
    assert result == ""
    text, tool, result, failure = parse_opencode_line(
        '{"type":"error","error":{"name":"APIError","data":{"message":"模型不可用"}}}'
    )
    assert failure == "模型不可用"
    assert parse_opencode_line('{"type":"step_start"}') == ("", "", "", "")


def test_parse_qoder_stream() -> None:
    text, tool, result = parse_qoder_line(
        '{"type":"assistant","message":{"content":[{"type":"text","text":"先看文件"},{"type":"function","name":"Read"}]}}'
    )
    assert text == "先看文件"
    assert tool == "Read"
    assert result == ""
    text, tool, result = parse_qoder_line(
        '{"type":"result","subtype":"success","result":"已经改完"}'
    )
    assert result == "已经改完"


def test_parse_trae_stream() -> None:
    text, tool, result = parse_trae_line(
        '{"type":"item.started","item":{"type":"command_execution","command":"ls"}}'
    )
    assert tool == "ls"
    text, tool, result = parse_trae_line(
        '{"type":"item.completed","item":{"type":"agent_message","text":"结构如下"}}'
    )
    assert result == "结构如下"


def test_qoder_rejects_ide_and_keeps_cli(monkeypatch, tmp_path) -> None:
    ide = tmp_path / "Programs" / "Qoder" / "Qoder.exe"
    ide.parent.mkdir(parents=True)
    ide.write_bytes(b"")
    cli = tmp_path / "qodercli.exe"
    cli.write_bytes(b"")

    def fake_which(name: str) -> str | None:
        if name == "qoder":
            return str(ide)
        return None

    monkeypatch.setattr("app.agent.qoder_cli.shutil.which", fake_which)
    monkeypatch.setattr("app.agent.qoder_cli._cli_candidates", lambda: (cli,))
    assert _is_qoder_ide(str(ide))
    assert not _is_qoder_ide(str(cli))
    assert QoderCliHarness().resolve_launch() == [str(cli)]


def test_trae_rejects_ide_and_open_source_cli() -> None:
    assert _is_rejected_trae(r"C:\Users\me\AppData\Local\Programs\Trae\Trae.exe")
    assert _is_rejected_trae(r"C:\Users\me\AppData\Roaming\npm\trae-cli.cmd")
    assert _is_rejected_trae(r"C:\cli\trae-agent.exe")
    assert not _is_rejected_trae(r"C:\Users\me\AppData\Local\Programs\TraeCLI\bin\traex.exe")


def test_trae_cmd_wrapper_resolves_native_exe(tmp_path) -> None:
    native = tmp_path / "traex.exe"
    native.write_bytes(b"")
    wrapper = tmp_path / "traecli.cmd"
    wrapper.write_text('@echo off\r\n"%~dp0traex.exe" %*\r\n', encoding="utf-8")
    assert resolve_launch(str(wrapper)) == [str(native)]


def test_workbuddy_display_name_keeps_workbuddy_id() -> None:
    harness = WorkBuddyHarness()
    assert harness.harness_id == "workbuddy"
    assert harness.display_name == "WorkBuddy"


def test_cmd_wrapper_resolves_node_script(tmp_path) -> None:
    script = tmp_path / "cli.js"
    script.write_text("console.log(1)", encoding="utf-8")
    node = tmp_path / "node.exe"
    node.write_bytes(b"")
    wrapper = tmp_path / "pi.cmd"
    wrapper.write_text(
        f'@echo off\r\n"%dp0%\\node.exe" "%dp0%\\cli.js" %*\r\n',
        encoding="utf-8",
    )
    assert resolve_launch(str(wrapper)) == [str(node), str(script)]


def test_muse_native_binary_prefers_install_dir(tmp_path) -> None:
    older = tmp_path / "muse-bin-1.4.0.exe"
    newer = tmp_path / "muse-bin-1.5.5.exe"
    older.write_bytes(b"")
    newer.write_bytes(b"")
    found = find_muse_native(tmp_path)
    assert found == str(newer)


def test_grok_rejects_cursor_wrapper_path() -> None:
    assert _is_cursor_wrapper(r"D:\Cursor\cursor\resources\app\bin\grok-build.cmd")
    assert not _is_cursor_wrapper(r"C:\Users\me\.grok\bin\grok.exe")


def test_missing_cli_is_unavailable(monkeypatch) -> None:
    monkeypatch.setattr("app.agent.cli_harness.shutil.which", lambda _name: None)
    monkeypatch.setattr("app.agent.pi_cli._cli_candidates", lambda: ())
    info = PiCliHarness().detect()
    assert info.available is False
    assert "Pi" in info.note


class _PiFailProc:
    def __init__(self) -> None:
        self.stdout = io.StringIO(
            '{"type":"message_end","message":{"role":"assistant","content":[],'
            '"stopReason":"error","errorMessage":"模型失败"}}\n'
        )
        self.stderr = io.StringIO("")
        self.returncode = 0
        self.pid = 7

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def poll(self) -> int:
        return 0

    def kill(self) -> None:
        return None


def test_pi_json_failure_is_job_failure_even_when_exit_zero(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "app.agent.pi_cli.PiCliHarness.resolve_launch",
        lambda self: ["C:/cli/pi.exe"],
    )
    monkeypatch.setattr("app.agent.cli_harness.subprocess.Popen", lambda **_kwargs: _PiFailProc())
    harness = PiCliHarness()
    try:
        harness.run("做完", str(tmp_path), lambda _k, _t: None, 5)
    except HarnessError as exc:
        assert "模型失败" in exc.detail
    else:
        raise AssertionError("Pi JSON 失败应视为任务失败")


def test_registry_keeps_original_order_and_adds_new_ids() -> None:
    set_harnesses_for_tests(None)
    ids = [item.harness_id for item in registered_harnesses()]
    assert ids[:4] == ["claude", "cursor", "agy", "workbuddy"]
    assert ids[4:] == [
        "pi",
        "dsh",
        "kimi",
        "minimax",
        "codex",
        "grok",
        "muse",
        "zcode",
        "copilot",
        "gemini",
        "qoder",
        "qoder-cn",
        "trae",
        "opencode",
    ]
