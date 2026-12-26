"""Agent CLI 读取 stdout 失败时返回明确的 HarnessError。"""

from __future__ import annotations

import io

import pytest

from app.agent.cli_harness import parse_stream_line, read_run
from app.agent.harness import HarnessError


class _BrokenStdout:
    def __iter__(self) -> _BrokenStdout:
        return self

    def __next__(self) -> str:
        raise OSError("stdout broken")


class _BrokenStdoutProc:
    def __init__(self) -> None:
        self.stdout = _BrokenStdout()
        self.stderr = io.StringIO("")
        self.returncode: int | None = None
        self.pid = 11
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        self.returncode = 0
        return 0

    def poll(self) -> int | None:
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = 1


def test_read_run_stdout_failure_raises_harness_error() -> None:
    proc = _BrokenStdoutProc()
    cancelled = {"value": False}

    def cancel() -> None:
        cancelled["value"] = True
        proc.kill()

    with pytest.raises(HarnessError, match="无法读取 Agent 输出") as caught:
        read_run(
            proc,
            lambda _kind, _text: None,
            5,
            cancel,
            parse_line=parse_stream_line,
            empty_result="空结果",
            failure_detail=lambda _stderr, _result, code: f"失败 {code}",
        )
    assert not isinstance(caught.value, UnboundLocalError)
    assert cancelled["value"] is True
    assert proc.killed is True


class _OkStdoutProc:
    def __init__(self) -> None:
        self.stdout = io.StringIO('{"type":"result","result":"完成"}\n')
        self.stderr = io.StringIO("")
        self.returncode: int | None = None
        self.pid = 12
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        self.returncode = 0
        return 0

    def poll(self) -> int | None:
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = 1


class _WaitFailProc(_OkStdoutProc):
    def wait(self, timeout: float | None = None) -> int:
        raise OSError("wait failed")


class _BrokenStderr:
    def read(self) -> str:
        raise OSError("stderr broken")


class _StderrFailProc(_OkStdoutProc):
    def __init__(self) -> None:
        super().__init__()
        self.stderr = _BrokenStderr()
        self.returncode = 0


def _read(proc: object) -> str:
    return read_run(
        proc,
        lambda _kind, _text: None,
        5,
        lambda: None,
        parse_line=parse_stream_line,
        empty_result="空结果",
        failure_detail=lambda _stderr, _result, code: f"失败 {code}",
    )


def test_read_run_wait_failure_raises_harness_error() -> None:
    with pytest.raises(HarnessError, match="无法读取 Agent 输出"):
        _read(_WaitFailProc())


def test_read_run_stderr_failure_raises_harness_error() -> None:
    with pytest.raises(HarnessError, match="无法读取 Agent 输出"):
        _read(_StderrFailProc())
