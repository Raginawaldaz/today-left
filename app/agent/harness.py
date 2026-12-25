"""本机 Agent harness 的统一接口：探测、执行、进度与取消。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

ProgressCallback = Callable[[str, str], None]
MODE_AGENT = "agent"
MODE_PLAN = "plan"
MODE_ASK = "ask"


@dataclass(frozen=True)
class HarnessInfo:
    """一次探测得到的 harness 可用性。"""

    harness_id: str
    display_name: str
    available: bool
    note: str
    install_hint: str


@dataclass(frozen=True)
class RunOptions:
    """一次派发可选的模型、思考强度和执行模式；空串表示跟随 CLI 默认。"""

    model: str = ""
    effort: str = ""
    mode: str = ""


def chosen_options(options: RunOptions | None) -> RunOptions:
    """缺省时返回空选项，表示全部跟随默认。"""
    if options is None:
        return RunOptions()
    return options


class HarnessError(Exception):
    """harness 执行失败，detail 可直接给界面。"""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class HarnessStartError(HarnessError):
    """进程未能启动，允许按上限重试。"""


class HarnessLoginError(HarnessError):
    """CLI 尚未登录，需要先完成一次登录流程。"""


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
        options: RunOptions | None = None,
    ) -> str:
        """在指定目录执行一次任务，返回最终文本。"""

    @abstractmethod
    def cancel(self) -> None:
        """终止当前执行中的子进程。"""
