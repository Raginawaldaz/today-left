"""Agent 任务运行器：并发、取消与重试上限。"""

from __future__ import annotations

import time

from app.agent.harness import RunOptions
from app.agent.job import (
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    clear_task_jobs,
    reset_job_runner_for_tests,
    job_snapshot,
    start_job,
    cancel_job,
    task_jobs_snapshot,
)
from app.agent.registry import set_harnesses_for_tests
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
    assert fake.run_options == [RunOptions()]


def test_job_passes_run_options_to_harness(tmp_path) -> None:
    fake = FakeHarness(result="汇报完成")
    set_harnesses_for_tests([fake])
    options = RunOptions(model="sonnet", effort="high", mode="plan")
    started = start_job("fake", "做事", str(tmp_path), options=options)
    assert started["ok"] is True
    _wait_done()
    assert fake.run_options == [options]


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
    monkeypatch.setattr("app.agent.job.time.sleep", lambda _s: None)
    start_job("fake", "做事", str(tmp_path))
    snap = _wait_done()
    assert snap["status"] == STATUS_SUCCEEDED
    assert len(fake.runs) == 2


def test_task_job_keeps_task_id_and_previous_result(tmp_path) -> None:
    fake = FakeHarness(result="第一件完成")
    set_harnesses_for_tests([fake])
    start_job("fake", "任务A", str(tmp_path), 11)
    first = _wait_done()
    assert first["task_id"] == 11
    assert first["status"] == STATUS_SUCCEEDED
    fake.result = "第二件完成"
    start_job("fake", "任务B", str(tmp_path), 22)
    second = _wait_done()
    assert second["task_id"] == 22
    jobs = task_jobs_snapshot()
    assert jobs["11"]["result"] == "第一件完成"
    assert jobs["22"]["result"] == "第二件完成"


def test_prompt_job_has_no_task_id(tmp_path) -> None:
    fake = FakeHarness()
    set_harnesses_for_tests([fake])
    start_job("fake", "临时指令", str(tmp_path))
    snap = _wait_done()
    assert snap["task_id"] is None
    assert task_jobs_snapshot() == {}


def test_on_success_binds_job_to_recorded_task(tmp_path) -> None:
    fake = FakeHarness(result="做完了")
    set_harnesses_for_tests([fake])
    seen: list[str] = []

    def record(result: str) -> int:
        seen.append(result)
        return 77

    start_job("fake", "临时指令", str(tmp_path), on_success=record)
    snap = _wait_done()
    assert seen == ["做完了"]
    assert snap["task_id"] == 77
    assert task_jobs_snapshot()["77"]["result"] == "做完了"


def test_on_success_skipped_on_failure_and_errors_are_contained(tmp_path) -> None:
    set_harnesses_for_tests([FakeHarness(error="执行失败")])
    calls: list[str] = []
    start_job("fake", "做事", str(tmp_path), on_success=lambda r: calls.append(r))
    assert _wait_done()["status"] == STATUS_FAILED
    assert calls == []

    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness(result="好")])

    def boom(_result: str) -> int:
        raise RuntimeError("记账失败")

    start_job("fake", "做事", str(tmp_path), on_success=boom)
    snap = _wait_done()
    assert snap["status"] == STATUS_SUCCEEDED
    assert snap["task_id"] is None


def test_clear_task_jobs_hides_history(tmp_path) -> None:
    fake = FakeHarness(result="做完了")
    set_harnesses_for_tests([fake])
    start_job("fake", "任务A", str(tmp_path), 11)
    _wait_done()
    assert "11" in task_jobs_snapshot()
    clear_task_jobs()
    assert task_jobs_snapshot() == {}
