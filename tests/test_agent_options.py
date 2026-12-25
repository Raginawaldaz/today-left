"""Agent 模型列表解析、选项校正和卡片记忆。"""

from __future__ import annotations

import time

from app.agent.claude_cli import ClaudeCliHarness
from app.agent.harness import RunOptions
from app.agent.job import reset_job_runner_for_tests
from app.agent.options import (
    clear_model_cache_for_tests,
    list_run_choices,
    parse_agy_models,
    parse_cursor_models,
    parse_opencode_models,
    parse_pi_models,
    parse_workbuddy_models,
    sanitize_run_options,
)
from app.agent.registry import set_harnesses_for_tests
from app.pet.card import PetCardApi
from tests.fakes import FakeHarness


def setup_function() -> None:
    clear_model_cache_for_tests()
    set_harnesses_for_tests(None)
    reset_job_runner_for_tests()


def teardown_function() -> None:
    clear_model_cache_for_tests()
    set_harnesses_for_tests(None)
    reset_job_runner_for_tests()


def test_parse_model_lists() -> None:
    agy = parse_agy_models(
        "Fetching available models...\n"
        "gemini-helium-high\tGemini Helium (High)\n"
        "gemini-helium-low\tGemini Helium (Low)\n"
    )
    assert agy == [
        {"id": "gemini-helium-high", "name": "Gemini Helium (High)"},
        {"id": "gemini-helium-low", "name": "Gemini Helium (Low)"},
    ]
    pi = parse_pi_models(
        "provider             model           context  max-out  thinking  images\n"
        "cc-switch-deep-seek  deepseek-flash  1M       384K     yes       yes\n"
    )
    assert pi == [{"id": "cc-switch-deep-seek/deepseek-flash", "name": "deepseek-flash"}]
    cursor = parse_cursor_models("auto - Auto\ncomposer-2.5 - Composer 2.5\n")
    assert cursor[0] == {"id": "auto", "name": "Auto"}
    workbuddy = parse_workbuddy_models(
        "Currently supported: (auto, glm-5.1, kimi-k2.5)"
    )
    assert [item["id"] for item in workbuddy] == ["auto", "glm-5.1", "kimi-k2.5"]
    opencode = parse_opencode_models(
        "anthropic/claude-sonnet-4\nopenai/gpt-5\nanthropic/claude-sonnet-4\nnoise line\n"
    )
    assert [item["id"] for item in opencode] == ["anthropic/claude-sonnet-4", "openai/gpt-5"]


def test_claude_choices_and_sanitize_drop_unknown_values() -> None:
    set_harnesses_for_tests([ClaudeCliHarness()])
    payload = list_run_choices("claude")
    assert [item["id"] for item in payload["models"]] == ["fable", "opus", "sonnet"]
    assert [item["id"] for item in payload["modes"]] == ["agent", "plan"]
    chosen = sanitize_run_options("claude", "sonnet", "high", "plan")
    assert chosen == RunOptions(model="sonnet", effort="high", mode="plan")
    dropped = sanitize_run_options("claude", "not-a-model", "ultra", "yolo")
    assert dropped == RunOptions(model="", effort="", mode="agent")


def test_unknown_harness_has_no_run_choices() -> None:
    set_harnesses_for_tests([FakeHarness()])
    payload = list_run_choices("fake")
    assert payload["models"] == []
    assert payload["efforts"] == []
    assert payload["modes"] == []
    assert sanitize_run_options("fake", "sonnet", "high", "plan") == RunOptions()


def test_card_remembers_run_options_and_passes_them_on_dispatch(
    client, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    fake = FakeHarness(harness_id="claude")
    set_harnesses_for_tests([fake, ClaudeCliHarness()])
    api = PetCardApi(lambda: None, lambda: None, lambda: None)
    saved = api.select_run_options("claude", "opus", "medium", "plan")
    assert saved["ok"] is True
    assert saved["selected_run"] == {"model": "opus", "effort": "medium", "mode": "plan"}
    status = api.agent_status()
    assert status["selected_run"]["model"] == "opus"
    choices = api.agent_options("claude")
    assert choices["selected"]["effort"] == "medium"
    started = api.dispatch_prompt(
        "整理目录",
        str(tmp_path),
        "claude",
        {"model": "opus", "effort": "medium", "mode": "plan"},
    )
    assert started["ok"] is True
    deadline_snap = _wait_fake(fake)
    assert deadline_snap is True
    assert fake.run_options[-1] == RunOptions(
        model="opus",
        effort="medium",
        mode="plan",
        session_title="整理目录",
    )


def _wait_fake(fake: FakeHarness, timeout: float = 2.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if fake.runs:
            return True
        time.sleep(0.02)
    return False
