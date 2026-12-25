"""Agent 任务运行器：并发、取消与重试上限。"""

from __future__ import annotations

import time

from app.agent_job import (
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    reset_job_runner_for_tests,
    job_snapshot,
    start_job,
    cancel_job,
)
from app.agent_registry import set_harnesses_for_tests
from tests.fakes import FakeHarness


def setup_function() -> None:
    set_harnesses_for_tests(None)
    reset_job_runner_for_tests()


def teardown_function() -> None:
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def _wait_done(timeout: float = 2.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = job_snapshot()
        if snap["status"] != STATUS_RUNNING:
            return snap
        time.sleep(0.02)
    raise AssertionError("任务未在时限内结束")


def test_job_runs_fake_harness(tmp_path) -> None:
    fake = FakeHarness(result="汇报完成")
    set_harnesses_for_tests([fake])
    started = start_job("fake", "做事", str(tmp_path))
    assert started["ok"] is True
    snap = _wait_done()
    assert snap["status"] == STATUS_SUCCEEDED
    assert snap["result"] == "汇报完成"
    assert fake.runs == [("做事", str(tmp_path))]


def test_second_job_is_rejected_while_running(tmp_path) -> None:
    fake = FakeHarness(block=True)
    set_harnesses_for_tests([fake])
    first = start_job("fake", "第一件", str(tmp_path))
    assert first["ok"] is True
    assert fake.started.wait(timeout=2)
    second = start_job("fake", "第二件", str(tmp_path))
    assert second["ok"] is False
    assert second.get("busy") is True
    cancel_job()
    _wait_done()
    assert len(fake.runs) == 1


def test_execution_failure_is_not_retried(tmp_path) -> None:
    fake = FakeHarness(error="执行失败")
    set_harnesses_for_tests([fake])
    start_job("fake", "做事", str(tmp_path))
    snap = _wait_done()
    assert snap["status"] == STATUS_FAILED
    assert len(fake.runs) == 1


def test_start_failure_retries_once(tmp_path, monkeypatch) -> None:
    fake = FakeHarness(start_failures=1, result="重试后成功")
    set_harnesses_for_tests([fake])
    monkeypatch.setattr("app.agent_job.time.sleep", lambda _s: None)
    start_job("fake", "做事", str(tmp_path))
    snap = _wait_done()
    assert snap["status"] == STATUS_SUCCEEDED
    assert len(fake.runs) == 2
