"""测试用的假 Agent harness。"""

from __future__ import annotations

import threading

from app.agent.harness import (
    AgentHarness,
    HarnessError,
    HarnessInfo,
    HarnessStartError,
    ProgressCallback,
    RunOptions,
)


class FakeHarness(AgentHarness):
    """可控的假执行器，不启动外部进程。"""

    def __init__(
        self,
        *,
        harness_id: str = "fake",
        display_name: str = "Fake Agent",
        available: bool = True,
        result: str = "已完成",
        error: str = "",
        start_failures: int = 0,
        block: bool = False,
    ) -> None:
        self.harness_id = harness_id
        self.display_name = display_name
        self.available = available
        self.result = result
        self.error = error
        self.start_failures = start_failures
        self.block = block
        self.runs: list[tuple[str, str]] = []
        self.run_options: list[RunOptions | None] = []
        self.cancel_calls = 0
        self.started = threading.Event()
        self.release = threading.Event()

    def detect(self) -> HarnessInfo:
        return HarnessInfo(
            harness_id=self.harness_id,
            display_name=self.display_name,
            available=self.available,
            note="可用" if self.available else "不可用",
            install_hint="install-fake",
        )

    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
        options: RunOptions | None = None,
    ) -> str:
        self.runs.append((prompt, cwd))
        self.run_options.append(options)
        if self.start_failures > 0:
            self.start_failures -= 1
            raise HarnessStartError("无法启动")
        on_progress("tool", "Read")
        on_progress("text", "正在处理")
        self.started.set()
        if self.block:
            self.release.wait(timeout=5)
        if self.error:
            raise HarnessError(self.error)
        return self.result

    def cancel(self) -> None:
        self.cancel_calls += 1
        self.release.set()
