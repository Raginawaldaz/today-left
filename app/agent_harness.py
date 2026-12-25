"""本机 Agent harness 的统一接口：探测、执行、进度与取消。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

ProgressCallback = Callable[[str, str], None]


@dataclass(frozen=True)
class HarnessInfo:
    """一次探测得到的 harness 可用性。"""

    harness_id: str
    display_name: str
    available: bool
    note: str
    install_hint: str


class HarnessError(Exception):
    """harness 执行失败，detail 可直接给界面。"""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class HarnessStartError(HarnessError):
    """进程未能启动，允许按上限重试。"""


class AgentHarness(ABC):
    """可调度的本机 Agent 执行后端。"""

    harness_id: str
    display_name: str

    @abstractmethod
    def detect(self) -> HarnessInfo:
        """检查本机是否具备该 harness 的官方入口。"""

    @abstractmethod
    def run(
        self,
        prompt: str,
        cwd: str,
        on_progress: ProgressCallback,
        timeout_s: float,
    ) -> str:
        """在指定目录执行一次任务，返回最终文本。"""

    @abstractmethod
    def cancel(self) -> None:
        """终止当前执行中的子进程。"""
