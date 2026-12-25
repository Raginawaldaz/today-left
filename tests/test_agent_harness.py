"""Agent harness 注册表与默认选择。"""

from __future__ import annotations

from app.agent.registry import (
    default_harness_id,
    get_harness,
    list_harnesses,
    set_harnesses_for_tests,
)
from tests.fakes import FakeHarness


def setup_function() -> None:
    set_harnesses_for_tests(None)


def teardown_function() -> None:
    set_harnesses_for_tests(None)


def test_registry_lists_injected_harnesses() -> None:
    fake = FakeHarness()
    set_harnesses_for_tests([fake])
    items = list_harnesses()
    assert len(items) == 1
    assert items[0].harness_id == "fake"
    assert items[0].available is True
    assert default_harness_id() == "fake"
    assert get_harness("fake") is fake
    assert get_harness("missing") is None


def test_default_harness_prefers_available() -> None:
    blocked = FakeHarness(harness_id="blocked", available=False)
    ready = FakeHarness(harness_id="ready", available=True)
    set_harnesses_for_tests([blocked, ready])
    assert default_harness_id() == "ready"
    assert get_harness("") is ready
