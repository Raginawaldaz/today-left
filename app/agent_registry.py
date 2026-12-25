"""已接入的 Agent harness 注册表。"""

from __future__ import annotations

from app.agent_harness import AgentHarness, HarnessInfo
from app.services.agy_cli import AgyCliHarness
from app.services.claude_cli import ClaudeCliHarness
from app.services.cursor_agent import CursorAgentHarness
from app.services.workbuddy import WorkBuddyHarness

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
