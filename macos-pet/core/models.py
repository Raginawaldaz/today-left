"""Domain constants, schema, validation, and report formatting."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

PRIORITY_ORDER: dict[str, int] = {"high": 0, "medium": 1, "low": 2}
PRIORITY_LABELS: dict[str, str] = {"high": "高优先级", "medium": "中优先级", "low": "低优先级"}
VALID_STATUSES: set[str] = {"draft", "todo", "done"}
UNASSIGNED_PROJECT_NAME = "无项目"

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'medium',
    due_date TEXT,
    status TEXT NOT NULL DEFAULT 'todo',
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def default_data_dir() -> Path:
    override = os.environ.get("TODAY_LEFT_DATA_DIR")
    base = Path(override).expanduser() if override else (Path.home() / ".today-left")
    base.mkdir(parents=True, exist_ok=True)
    return base


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def local_today(override: str | None = None) -> date:
    if override:
        return date.fromisoformat(override)
    return date.today()


def validate_priority(value: str | None) -> str:
    p = (value or "medium").strip().lower()
    return p if p in PRIORITY_ORDER else "medium"


def validate_due_date(value: str | None) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    return date.fromisoformat(str(value).strip()[:10]).isoformat()


def validate_status(value: str | None) -> str:
    s = (value or "todo").strip().lower()
    if s not in VALID_STATUSES:
        raise ValueError(f"无效状态: {value}")
    return s


def sort_tasks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(item: dict[str, Any]) -> tuple[int, str, int]:
        due = item["due_date"] or "9999-99-99"
        return (PRIORITY_ORDER.get(item["priority"], 9), due, int(item["id"]))

    return sorted(items, key=key)


def compute_weekly_range(preset: str, start: str | None, end: str | None, today: date) -> tuple[str, str]:
    if start and end:
        return min(start, end), max(start, end)
    if preset == "last-week":
        monday = today - timedelta(days=today.weekday() + 7)
        return monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    if preset == "last-7":
        return (today - timedelta(days=6)).isoformat(), today.isoformat()
    monday = today - timedelta(days=today.weekday())
    return monday.isoformat(), (monday + timedelta(days=6)).isoformat()


def _task_line(task: dict[str, Any], *, with_date: bool) -> str:
    label = PRIORITY_LABELS.get(task["priority"], PRIORITY_LABELS["medium"])
    prefix = ""
    if with_date and task.get("completed_at"):
        prefix = f"{task['completed_at'][:10]} "
    line = f"- {prefix}{task['title']}（{label}）"
    if task.get("detail"):
        line += f"\n  {task['detail']}"
    return line


def group_by_project(tasks: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for task in tasks:
        name = (task.get("project_name") or "").strip() or UNASSIGNED_PROJECT_NAME
        if name not in groups:
            groups[name] = []
            order.append(name)
        groups[name].append(task)
    return [(name, groups[name]) for name in order]


def format_plain_report(
    done_tasks: list[dict[str, Any]],
    incomplete_tasks: list[dict[str, Any]] | None = None,
) -> str:
    lines = ["已完成任务："]
    if done_tasks:
        for name, items in group_by_project(done_tasks):
            lines.append(f"【{name}】")
            for task in items:
                lines.append(_task_line(task, with_date=True))
    else:
        lines.append("（无）")
    if incomplete_tasks is not None:
        lines.append("")
        lines.append("未完成任务（参考）：")
        if incomplete_tasks:
            for name, items in group_by_project(incomplete_tasks):
                lines.append(f"【{name}】")
                for task in items:
                    lines.append(_task_line(task, with_date=False))
        else:
            lines.append("（无）")
    return "\n".join(lines).strip() + "\n"
