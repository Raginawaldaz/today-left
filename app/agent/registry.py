"""已接入的 Agent harness 注册表。"""

from __future__ import annotations

from app.agent.agy_cli import AgyCliHarness
from app.agent.claude_cli import ClaudeCliHarness
from app.agent.codex_cli import CodexCliHarness
from app.agent.copilot_cli import CopilotCliHarness
from app.agent.cursor_agent import CursorAgentHarness
from app.agent.dsh_cli import DshCliHarness
from app.agent.gemini_cli import GeminiCliHarness
from app.agent.grok_cli import GrokCliHarness
from app.agent.harness import AgentHarness, HarnessInfo
from app.agent.kimi_cli import KimiCliHarness
from app.agent.minimax_cli import MiniMaxCliHarness
from app.agent.muse_cli import MuseCliHarness
from app.agent.opencode_cli import OpencodeCliHarness
from app.agent.pi_cli import PiCliHarness
from app.agent.qoder_cli import QoderCliHarness
from app.agent.qoder_cn_cli import QoderCnCliHarness
from app.agent.trae_cli import TraeCliHarness
from app.agent.workbuddy import WorkBuddyHarness
from app.agent.zcode_cli import ZcodeCliHarness

_TEST_HARNESSES: list[AgentHarness] | None = None
_DEFAULT_HARNESSES: list[AgentHarness] | None = None


def _builtin_harnesses() -> list[AgentHarness]:
    global _DEFAULT_HARNESSES
    if _DEFAULT_HARNESSES is None:
        _DEFAULT_HARNESSES = [
            ClaudeCliHarness(),
            CursorAgentHarness(),
            AgyCliHarness(),
            WorkBuddyHarness(),
            PiCliHarness(),
            DshCliHarness(),
            KimiCliHarness(),
            MiniMaxCliHarness(),
            CodexCliHarness(),
            GrokCliHarness(),
            MuseCliHarness(),
            ZcodeCliHarness(),
            CopilotCliHarness(),
            GeminiCliHarness(),
            QoderCliHarness(),
            QoderCnCliHarness(),
            TraeCliHarness(),
            OpencodeCliHarness(),
        ]
    return _DEFAULT_HARNESSES


def set_harnesses_for_tests(harnesses: list[AgentHarness] | None) -> None:
    """测试时替换注册表；传入 None 恢复内置列表。"""
    global _TEST_HARNESSES
    _TEST_HARNESSES = harnesses


def registered_harnesses() -> list[AgentHarness]:
    """返回当前注册的 harness 实例。"""
    if _TEST_HARNESSES is not None:
        return list(_TEST_HARNESSES)
    return list(_builtin_harnesses())


def list_harnesses() -> list[HarnessInfo]:
    """探测全部已注册 harness。"""
    return [item.detect() for item in registered_harnesses()]


def get_harness(harness_id: str) -> AgentHarness | None:
    """按 id 取 harness；空 id 时返回第一个可用项。"""
    wanted = str(harness_id or "").strip()
    items = registered_harnesses()
    if wanted:
        for item in items:
            if item.harness_id == wanted:
                return item
        return None
    for item in items:
        if item.detect().available:
            return item
    return items[0] if items else None


def default_harness_id() -> str:
    """当前默认 harness：第一个可用项，否则第一项。"""
    chosen = get_harness("")
    if chosen is None:
        return ""
    return chosen.harness_id
