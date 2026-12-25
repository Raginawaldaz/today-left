"""桌宠读写今日清单：数据走现有内存库，未登录时不返回任务。"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Callable, TypeVar

from pydantic import ValidationError

from app.core import db
from app.core.schemas import TaskCreate
from app.core.session import SessionError, is_logged_in
from app.pet.quick_syntax import QuickEntry, parse_quick_line

T = TypeVar("T")
LOGGED_OUT_DETAIL = "请先登录"


class PetAccessError(Exception):
    """桌宠当前不能访问清单。"""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _call_store(action: Callable[[], T]) -> T:
    """执行一次清单读写；会话失效或连接已关闭时按未登录处理。"""
    if not is_logged_in():
        raise PetAccessError(LOGGED_OUT_DETAIL)
    try:
        return action()
    except (SessionError, sqlite3.ProgrammingError) as exc:
        raise PetAccessError(LOGGED_OUT_DETAIL) from exc


def _due_text(value: object) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def _day_text(value: object) -> str:
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _task_payload(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(task["id"]),
        "project_id": task.get("project_id"),
        "project_name": task.get("project_name"),
        "title": str(task["title"]),
        "detail": str(task.get("detail") or ""),
        "priority": str(task["priority"]),
        "due_date": _due_text(task.get("due_date")),
        "due_time": task.get("due_time"),
        "status": str(task["status"]),
        "created_at": str(task["created_at"]),
        "completed_at": task.get("completed_at"),
    }


def _serialize_tasks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_task_payload(item) for item in items]


def pet_snapshot() -> dict[str, Any]:
    """返回与桌宠看板字段对齐的今日快照。未登录时抛出 PetAccessError。"""

    def load() -> dict[str, Any]:
        board = db.today_board()
        overdue = _serialize_tasks(board["overdue"])
        due_today = _serialize_tasks(board["due_today"])
        in_progress = _serialize_tasks(board["in_progress"])
        later = _serialize_tasks(board["later"])
        done_today = _serialize_tasks(board["done_today"])
        remaining = int(board["remaining"])
        return {
            "logged_in": True,
            "today": _day_text(board["today"]),
            "drafts": [],
            "overdue": overdue,
            "due_today": due_today,
            "in_progress": in_progress,
            "later": later,
            "done_today": done_today,
            "counts": {
                "drafts": 0,
                "overdue": len(overdue),
                "due_today": len(due_today),
                "in_progress": len(in_progress),
                "later": len(later),
                "done_today": len(done_today),
                "remaining": remaining,
                "unconfirmed_total": remaining,
            },
            "needs_reminder": remaining > 0,
            "snooze_until": None,
        }

    return _call_store(load)


def set_done(task_id: int, done: bool) -> dict[str, Any]:
    """把任务标为完成或未完成，并返回更新后的任务。"""
    status = "done" if done else "todo"

    def write() -> dict[str, Any]:
        updated = db.update_task(int(task_id), {"status": status})
        if updated is None:
            raise PetAccessError("任务不存在")
        return _task_payload(updated)

    return _call_store(write)


TITLE_MAX = 200
DETAIL_MAX = 4000


def split_quick_text(text: str) -> tuple[str, str]:
    """把快速输入拆成标题和详情。单行且不超过 200 字时详情为空。"""
    clean = str(text or "").strip()
    if not clean:
        return "", ""
    first = clean.splitlines()[0].strip() or clean[:TITLE_MAX]
    if "\n" not in clean and "\r" not in clean and len(clean) <= TITLE_MAX:
        return clean, ""
    return first[:TITLE_MAX], clean[:DETAIL_MAX]


def _apply_quick_marks(text: str, today: date) -> tuple[str, QuickEntry]:
    """只解析第一行的标记，其余行原样保留。"""
    lines = str(text or "").strip().splitlines()
    if not lines:
        return "", parse_quick_line("", today)
    entry = parse_quick_line(lines[0], today)
    return "\n".join([entry.title, *lines[1:]]), entry


def _resolve_project_id(project_name: str) -> int | None:
    """按名称找项目；没有同名项目时新建。"""
    if not project_name:
        return None
    found = db.find_project_by_name(project_name)
    if found is not None:
        return int(found["id"])
    return int(db.create_project(project_name, "")["id"])


def _entry_due_date(entry: QuickEntry, today: date) -> date | None:
    """标记里的日期优先；#无 表示不设日期；都没有时默认今天。"""
    if entry.clear_due:
        return None
    return entry.due_date or today


def quick_add(title: str) -> dict[str, Any]:
    """快速新增一条待办。第一行可用 !高 #明天 @项目 标记，多行或超长内容写入详情。

    截止日期缺省为今天；#无 表示不设截止日期。@项目 不存在时自动新建。
    """
    today = date.today()
    cleaned, entry = _apply_quick_marks(title, today)
    heading, detail = split_quick_text(cleaned)
    try:
        payload = TaskCreate(
            title=heading,
            detail=detail,
            priority=entry.priority,
            due_date=_entry_due_date(entry, today),
        )
    except ValidationError as exc:
        raise PetAccessError("任务标题无效") from exc

    def write() -> dict[str, Any]:
        created = db.create_task(
            payload.title,
            payload.detail,
            _resolve_project_id(entry.project_name),
            payload.priority,
            payload.due_date,
            payload.due_time,
        )
        return _task_payload(created)

    return _call_store(write)


def pet_public_snapshot() -> dict[str, Any]:
    """给界面用：未登录时只返回提示，不带任务字段。"""
    try:
        return pet_snapshot()
    except PetAccessError as exc:
        return {"logged_in": False, "detail": exc.detail}
