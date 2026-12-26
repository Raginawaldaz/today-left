"""任务截止前提醒：计算提醒档、剩余时间和待提醒列表。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from app.core import db
from app.core.logging_setup import get_logger
from app.core.session import is_logged_in

SLOT_HOUR = 60
SLOT_HALF_HOUR = 30
HOUR_SECONDS = SLOT_HOUR * 60
HALF_HOUR_SECONDS = SLOT_HALF_HOUR * 60
DEFAULT_DUE_HOUR = 23
DEFAULT_DUE_MINUTE = 59
TITLE_MAX_CHARS = 40


@dataclass(frozen=True)
class DueReminder:
    """一条待发出的截止提醒。"""

    task_id: int
    slot: int
    title: str
    message: str


def parse_due_time(value: str | None) -> time:
    """解析截止时间；空值按当天 23:59。"""
    if not value:
        return time(DEFAULT_DUE_HOUR, DEFAULT_DUE_MINUTE)
    text = str(value).strip()[:5]
    hour_text, minute_text = text.split(":", 1)
    return time(int(hour_text), int(minute_text))


def due_datetime(due_date: date, due_time: str | None) -> datetime:
    """截止日期加时间得到本地截止时刻。"""
    clock = parse_due_time(due_time)
    return datetime.combine(due_date, clock)


def remaining_seconds(due_at: datetime, now: datetime) -> float:
    """距离截止还剩多少秒，已过期为负数。"""
    return (due_at - now).total_seconds()


def remaining_label(seconds: float) -> str:
    """把剩余秒数说成「1小时」「半小时」或「N分钟」。"""
    minutes = max(1, int(math.ceil(seconds / 60.0)))
    if minutes == SLOT_HOUR:
        return "1小时"
    if minutes == SLOT_HALF_HOUR:
        return "半小时"
    if minutes > SLOT_HOUR:
        hours = minutes // 60
        rest = minutes % 60
        if rest == 0:
            return f"{hours}小时"
        return f"{hours}小时{rest}分钟"
    return f"{minutes}分钟"


def reminder_message(title: str, seconds: float) -> str:
    """生成「标题还有多久，记得做」。"""
    name = (title or "").strip() or "这件事"
    if len(name) > TITLE_MAX_CHARS:
        name = name[: TITLE_MAX_CHARS - 1] + "…"
    return f"{name}还有{remaining_label(seconds)}，记得做"


def pending_slot(task: dict[str, Any], now: datetime) -> int | None:
    """返回当前应提醒的档；无需提醒或截止时间非法时返回 None。"""
    if task.get("status") == "done":
        return None
    due_date = task.get("due_date")
    if due_date is None:
        return None
    try:
        if isinstance(due_date, str):
            due_date = date.fromisoformat(due_date[:10])
        due_at = due_datetime(due_date, task.get("due_time"))
    except ValueError:
        get_logger().error(
            "due_reminder_invalid_due_time task_id=%s",
            task.get("id"),
        )
        return None
    left = remaining_seconds(due_at, now)
    if left <= 0:
        return None
    if left <= HALF_HOUR_SECONDS:
        if task.get("reminded_30"):
            return None
        return SLOT_HALF_HOUR
    if left <= HOUR_SECONDS:
        if task.get("reminded_60"):
            return None
        return SLOT_HOUR
    return None


def collect_pending_reminders(now: datetime | None = None) -> list[DueReminder]:
    """扫描未完成任务，列出当前该发的截止提醒。未登录时返回空列表。"""
    if not is_logged_in():
        return []
    clock = now or datetime.now()
    pending: list[DueReminder] = []
    for task in db.list_tasks(status="todo"):
        try:
            slot = pending_slot(task, clock)
            if slot is None:
                continue
            due_date = task["due_date"]
            if isinstance(due_date, str):
                due_date = date.fromisoformat(due_date[:10])
            due_at = due_datetime(due_date, task.get("due_time"))
            left = remaining_seconds(due_at, clock)
        except ValueError:
            get_logger().exception(
                "due_reminder_invalid_due_time task_id=%s",
                task.get("id"),
            )
            continue
        pending.append(
            DueReminder(
                task_id=int(task["id"]),
                slot=slot,
                title=str(task["title"]),
                message=reminder_message(str(task["title"]), left),
            )
        )
    pending.sort(key=lambda item: (item.slot, item.task_id))
    return pending


def acknowledge_reminder(task_id: int, slot: int) -> None:
    """记录该任务这一档已经提醒过。"""
    db.mark_due_reminded(task_id, slot=slot)
