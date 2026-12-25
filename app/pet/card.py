"""桌宠今日卡片的进程内接口，不经过 HTTP。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.agent.dispatch import (
    agent_run_choices,
    agent_status,
    cancel_agent,
    dispatch_prompt,
    dispatch_task,
    open_agent_session,
    prepare_task,
    select_harness,
    select_run_options as save_run_options,
)
from app.pet.profile import card_profile
from app.pet.service import PetAccessError, pet_public_snapshot, quick_add, set_done


class PetCardApi:
    """供今日卡片页面调用的桌宠接口。"""

    def __init__(
        self,
        on_open_main: Callable[[], None],
        on_close: Callable[[], None],
        on_changed: Callable[[], None],
        on_choose_workdir: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self._on_open_main = on_open_main
        self._on_close = on_close
        self._on_changed = on_changed
        self._on_choose_workdir = on_choose_workdir

    def snapshot(self) -> dict[str, Any]:
        """返回今日快照；未登录时只有提示。"""
        return pet_public_snapshot()

    def profile(self, known_revision: int = -1) -> dict[str, Any]:
        """返回桌宠名字和头像；版本未变时只带回版本号。"""
        try:
            current = int(known_revision)
        except (TypeError, ValueError):
            current = -1
        return card_profile(current)

    def set_done(self, task_id: int, done: bool) -> dict[str, Any]:
        """勾选完成或撤销完成。"""
        try:
            task = set_done(int(task_id), bool(done))
        except PetAccessError as exc:
            return {"ok": False, "detail": exc.detail, "logged_in": False}
        except (TypeError, ValueError):
            return {"ok": False, "detail": "任务无效"}
        self._on_changed()
        return {"ok": True, "task": task}

    def quick_add(self, title: str) -> dict[str, Any]:
        """快速新增一条今日待办。"""
        try:
            task = quick_add(str(title or ""))
        except PetAccessError as exc:
            logged_in = exc.detail != "请先登录"
            return {"ok": False, "detail": exc.detail, "logged_in": logged_in}
        self._on_changed()
        return {"ok": True, "task": task}

    def open_main(self) -> dict[str, bool]:
        """打开主窗口。"""
        self._on_open_main()
        return {"ok": True}

    def close_card(self) -> dict[str, bool]:
        """收起今日卡片。"""
        self._on_close()
        return {"ok": True}

    def agent_status(self) -> dict[str, Any]:
        """返回可用 Agent 与当前执行状态。"""
        return agent_status()

    def select_agent(self, harness_id: str) -> dict[str, Any]:
        """记住今日卡片选中的 Agent。"""
        return select_harness(str(harness_id or ""))

    def agent_options(self, harness_id: str = "") -> dict[str, Any]:
        """返回该 Agent 可选的模型、思考强度和执行模式。"""
        return agent_run_choices(str(harness_id or ""))

    def select_run_options(
        self,
        harness_id: str,
        model: str = "",
        effort: str = "",
        mode: str = "",
    ) -> dict[str, Any]:
        """记住该 Agent 的模型、强度和模式。"""
        return save_run_options(
            str(harness_id or ""),
            str(model or ""),
            str(effort or ""),
            str(mode or ""),
        )

    def prepare_task(self, task_id: int) -> dict[str, Any]:
        """解析任务默认工作目录与确认提示词。"""
        try:
            return prepare_task(int(task_id))
        except (TypeError, ValueError):
            return {"ok": False, "detail": "任务无效"}

    def dispatch_task(
        self,
        task_id: int,
        harness_id: str = "",
        cwd: str = "",
        prompt: str = "",
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """把已有任务交给 Agent，可带上确认框改过的提示词。"""
        try:
            return dispatch_task(
                int(task_id),
                str(harness_id or ""),
                str(cwd or ""),
                str(prompt or ""),
                options if isinstance(options, dict) else None,
            )
        except (TypeError, ValueError):
            return {"ok": False, "detail": "任务无效"}

    def dispatch_prompt(
        self,
        text: str,
        cwd: str,
        harness_id: str = "",
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """把临时指令交给 Agent。"""
        return dispatch_prompt(
            str(text or ""),
            str(cwd or ""),
            str(harness_id or ""),
            options if isinstance(options, dict) else None,
        )

    def choose_workdir(self) -> dict[str, Any]:
        """弹出目录选择，供没有关联仓库时使用。"""
        chooser = self._on_choose_workdir
        if chooser is None:
            return {"ok": False, "detail": "当前无法选择目录"}
        return chooser()

    def cancel_agent(self) -> dict[str, Any]:
        """取消当前 Agent 任务。"""
        return cancel_agent()

    def open_agent_session(self, task_id: int | None = None) -> dict[str, Any]:
        """在对应 Agent 界面打开这次会话。"""
        if task_id is None or task_id == "":
            return open_agent_session(None)
        try:
            wanted = int(task_id)
        except (TypeError, ValueError):
            return {"ok": False, "detail": "任务无效"}
        if wanted <= 0:
            return open_agent_session(None)
        return open_agent_session(wanted)
