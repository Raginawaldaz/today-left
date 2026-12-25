"""每天 11:30 和 17:30 的待办汇总提醒：判断时段、生成文案和去重。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Any

from app.core import db
from app.core.session import SessionError, is_logged_in

MORNING_SLOT = time(11, 30)
AFTERNOON_SLOT = time(17, 30)
MORNING_LABEL = "11:30"
AFTERNOON_LABEL = "17:30"
TITLE_MAX_CHARS = 10
LISTED_TITLES = 2
MORE_SUFFIX = " 等"


@dataclass(frozen=True)
class PendingSummary:
    """一条待发出的汇总提醒。"""

    key: str
    message: str


def current_slot_key(now: datetime) -> str | None:
    """返回当前所处的汇总时段标记；11:30 之前返回 None。"""
    clock = now.time()
    if clock >= AFTERNOON_SLOT:
        label = AFTERNOON_LABEL
    elif clock >= MORNING_SLOT:
        label = MORNING_LABEL
    else:
        return None
    return f"{now.date().isoformat()} {label}"


def _short_title(title: object) -> str:
    name = str(title or "").strip() or "这件事"
    if len(name) > TITLE_MAX_CHARS:
        return name[: TITLE_MAX_CHARS - 1] + "…"
    return name


def summary_message(board: dict[str, Any]) -> str | None:
    """按今日看板生成汇总文案；没有待办时返回 None。"""
    groups = [board.get("overdue") or [], board.get("due_today") or [], board.get("in_progress") or []]
    tasks = [task for group in groups for task in group]
    if not tasks:
        return None
    head = f"今天还差 {len(tasks)} 件"
    overdue = len(groups[0])
    if overdue:
        head += f"（逾期 {overdue}）"
    listed = "、".join(_short_title(task.get("title")) for task in tasks[:LISTED_TITLES])
    more = MORE_SUFFIX if len(tasks) > LISTED_TITLES else ""
    return f"{head}：{listed}{more}"


def collect_pending_summary(now: datetime | None = None) -> PendingSummary | None:
    """返回当前该发的汇总提醒。没有待办时直接记为已处理；未登录返回 None。"""
    if not is_logged_in():
        return None
    key = current_slot_key(now or datetime.now())
    if key is None:
        return None
    try:
        if db.load_summary_sent() == key:
            return None
        message = summary_message(db.today_board())
        if message is None:
            db.save_summary_sent(key)
            return None
    except SessionError:
        return None
    return PendingSummary(key=key, message=message)


def acknowledge_summary(key: str) -> None:
    """记录该时段的汇总已经提醒过。"""
    db.save_summary_sent(key)
