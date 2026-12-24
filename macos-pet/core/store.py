"""SQLite repository layer for projects, tasks, drafts, board snapshots, and weekly data."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .models import (
    SCHEMA_SQL,
    compute_weekly_range,
    default_data_dir,
    format_plain_report,
    local_today,
    now_iso,
    sort_tasks,
    validate_due_date,
    validate_priority,
    validate_status,
)

TASK_SELECT = """
SELECT tasks.*, projects.name AS project_name
FROM tasks
LEFT JOIN projects ON projects.id = tasks.project_id
"""


def _project_from_row(row: sqlite3.Row, open_count: int = 0, draft_count: int = 0) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "summary": str(row["summary"]),
        "archived": bool(row["archived"]),
        "created_at": str(row["created_at"]),
        "open_count": int(open_count),
        "draft_count": int(draft_count),
    }


def _task_from_row(row: sqlite3.Row) -> dict[str, Any]:
    keys = set(row.keys())
    return {
        "id": int(row["id"]),
        "project_id": int(row["project_id"]) if row["project_id"] is not None else None,
        "project_name": str(row["project_name"]) if ("project_name" in keys and row["project_name"]) else None,
        "title": str(row["title"]),
        "detail": str(row["detail"]),
        "priority": str(row["priority"]),
        "due_date": str(row["due_date"]) if row["due_date"] else None,
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "completed_at": str(row["completed_at"]) if row["completed_at"] else None,
    }


class TaskStore:
    """Passwordless local SQLite repository shared across CLI, Skills, and macOS Pet App."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or default_data_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @property
    def db_path(self) -> Path:
        return self.base_dir / "tasks.db"

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # --- Settings ---

    def get_setting(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # --- Projects ---

    def list_projects(self, include_archived: bool = False) -> list[dict[str, Any]]:
        sql = """
        SELECT projects.*,
               COALESCE(SUM(CASE WHEN tasks.status = 'todo' THEN 1 ELSE 0 END), 0) AS open_count,
               COALESCE(SUM(CASE WHEN tasks.status = 'draft' THEN 1 ELSE 0 END), 0) AS draft_count
        FROM projects
        LEFT JOIN tasks ON tasks.project_id = projects.id
        """
        if not include_archived:
            sql += " WHERE projects.archived = 0"
        sql += " GROUP BY projects.id ORDER BY projects.created_at DESC, projects.id DESC"
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [_project_from_row(row, row["open_count"], row["draft_count"]) for row in rows]

    def _resolve_project_id(self, conn: sqlite3.Connection, ref: str | int | None) -> int | None:
        if ref is None or str(ref).strip() == "":
            return None
        text = str(ref).strip()
        if text.isdigit():
            row = conn.execute("SELECT id FROM projects WHERE id = ?", (int(text),)).fetchone()
            if row:
                return int(row["id"])
        row = conn.execute(
            "SELECT id FROM projects WHERE name = ? ORDER BY archived ASC, id DESC LIMIT 1",
            (text,),
        ).fetchone()
        if row:
            return int(row["id"])
        if not text.isdigit():
            cur = conn.execute(
                "INSERT INTO projects (name, summary, archived, created_at) VALUES (?, '', 0, ?)",
                (text, now_iso()),
            )
            return int(cur.lastrowid)
        raise ValueError(f"项目不存在: {ref}")

    def create_project(self, name: str, summary: str = "") -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("项目名称不能为空")
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO projects (name, summary, archived, created_at) VALUES (?, ?, 0, ?)",
                (clean_name, summary.strip(), now_iso()),
            )
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (cur.lastrowid,)).fetchone()
        assert row is not None
        return _project_from_row(row, 0, 0)

    def update_project(
        self,
        project_id: int,
        *,
        name: str | None = None,
        summary: str | None = None,
        archived: bool | None = None,
    ) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            if row is None:
                raise ValueError(f"项目不存在: {project_id}")
            new_name = name.strip() if name is not None else str(row["name"])
            if not new_name:
                raise ValueError("项目名称不能为空")
            new_summary = summary.strip() if summary is not None else str(row["summary"])
            new_archived = int(archived) if archived is not None else int(row["archived"])
            conn.execute(
                "UPDATE projects SET name = ?, summary = ?, archived = ? WHERE id = ?",
                (new_name, new_summary, new_archived, project_id),
            )
            updated = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        assert updated is not None
        return _project_from_row(updated)

    def delete_project(self, project_id: int) -> bool:
        with self.connect() as conn:
            conn.execute("UPDATE tasks SET project_id = NULL WHERE project_id = ?", (project_id,))
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            return cur.rowcount > 0

    # --- Tasks & Drafts ---

    def create_task(
        self,
        title: str,
        *,
        detail: str = "",
        project_ref: str | int | None = None,
        priority: str = "medium",
        due_date: str | None = None,
        status: str = "todo",
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("任务标题不能为空")
        clean_status = validate_status(status)
        clean_priority = validate_priority(priority)
        clean_due = validate_due_date(due_date)
        completed_at = local_today().isoformat() if clean_status == "done" else None

        with self.connect() as conn:
            pid = self._resolve_project_id(conn, project_ref)
            cur = conn.execute(
                """
                INSERT INTO tasks (project_id, title, detail, priority, due_date, status, created_at, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, clean_title, detail.strip(), clean_priority, clean_due, clean_status, now_iso(), completed_at),
            )
            row = conn.execute(TASK_SELECT + " WHERE tasks.id = ?", (cur.lastrowid,)).fetchone()
        assert row is not None
        return _task_from_row(row)

    def import_draft_payload(self, payload: dict[str, Any], status: str = "draft") -> dict[str, Any]:
        projects = payload.get("projects")
        if not isinstance(projects, list) or not projects:
            raise ValueError("JSON 必须包含非空 projects 数组")
        clean_status = validate_status(status)
        created_projects = 0
        created_tasks = 0
        created_ids: list[int] = []

        with self.connect() as conn:
            for item in projects:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                summary = str(item.get("summary") or "").strip()
                existing_id = item.get("existing_id")
                if not name and not existing_id:
                    continue

                if existing_id is not None:
                    row = conn.execute("SELECT id FROM projects WHERE id = ?", (int(existing_id),)).fetchone()
                    if row is None:
                        raise ValueError(f"要并入的项目不存在: {existing_id}")
                    project_id = int(row["id"])
                    if summary:
                        conn.execute("UPDATE projects SET summary = ? WHERE id = ?", (summary, project_id))
                else:
                    matched = conn.execute(
                        "SELECT id FROM projects WHERE name = ? ORDER BY archived ASC, id DESC LIMIT 1",
                        (name,),
                    ).fetchone()
                    if matched:
                        project_id = int(matched["id"])
                        if summary:
                            conn.execute("UPDATE projects SET summary = ? WHERE id = ?", (summary, project_id))
                    else:
                        cur = conn.execute(
                            "INSERT INTO projects (name, summary, archived, created_at) VALUES (?, ?, 0, ?)",
                            (name, summary, now_iso()),
                        )
                        project_id = int(cur.lastrowid)
                        created_projects += 1

                for task in item.get("tasks") or []:
                    if not isinstance(task, dict):
                        continue
                    t_title = str(task.get("title") or "").strip()
                    if not t_title:
                        continue
                    t_detail = str(task.get("detail") or "").strip()
                    t_priority = validate_priority(task.get("priority"))
                    t_due = validate_due_date(task.get("due_date"))
                    completed_at = local_today().isoformat() if clean_status == "done" else None
                    cur = conn.execute(
                        """
                        INSERT INTO tasks (project_id, title, detail, priority, due_date, status, created_at, completed_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (project_id, t_title, t_detail, t_priority, t_due, clean_status, now_iso(), completed_at),
                    )
                    created_ids.append(int(cur.lastrowid))
                    created_tasks += 1

        return {
            "created_projects": created_projects,
            "created_tasks": created_tasks,
            "task_ids": created_ids,
            "status": clean_status,
        }

    def confirm_drafts(self, task_ids: list[int] | None = None, *, confirm_all: bool = False) -> dict[str, Any]:
        with self.connect() as conn:
            if confirm_all:
                cur = conn.execute("UPDATE tasks SET status = 'todo' WHERE status = 'draft'")
                return {"confirmed": int(cur.rowcount)}
            if not task_ids:
                return {"confirmed": 0}
            placeholders = ",".join("?" for _ in task_ids)
            cur = conn.execute(
                f"UPDATE tasks SET status = 'todo' WHERE status = 'draft' AND id IN ({placeholders})",
                task_ids,
            )
            return {"confirmed": int(cur.rowcount)}

    def discard_drafts(self, task_ids: list[int] | None = None, *, discard_all: bool = False) -> dict[str, Any]:
        with self.connect() as conn:
            if discard_all:
                cur = conn.execute("DELETE FROM tasks WHERE status = 'draft'")
                return {"discarded": int(cur.rowcount)}
            if not task_ids:
                return {"discarded": 0}
            placeholders = ",".join("?" for _ in task_ids)
            cur = conn.execute(
                f"DELETE FROM tasks WHERE status = 'draft' AND id IN ({placeholders})",
                task_ids,
            )
            return {"discarded": int(cur.rowcount)}

    def set_tasks_status(self, task_ids: list[int], status: str) -> dict[str, Any]:
        clean_status = validate_status(status)
        if not task_ids:
            return {"updated": 0}
        today_str = local_today().isoformat()
        placeholders = ",".join("?" for _ in task_ids)
        with self.connect() as conn:
            if clean_status == "done":
                cur = conn.execute(
                    f"UPDATE tasks SET status = 'done', completed_at = COALESCE(completed_at, ?) WHERE id IN ({placeholders})",
                    [today_str, *task_ids],
                )
            else:
                cur = conn.execute(
                    f"UPDATE tasks SET status = ?, completed_at = NULL WHERE id IN ({placeholders})",
                    [clean_status, *task_ids],
                )
        return {"updated": int(cur.rowcount), "status": clean_status}

    def update_task(
        self,
        task_id: int,
        *,
        title: str | None = None,
        detail: str | None = None,
        priority: str | None = None,
        due_date: str | None = None,
        clear_due: bool = False,
        project_ref: str | int | None = None,
        clear_project: bool = False,
        status: str | None = None,
    ) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(TASK_SELECT + " WHERE tasks.id = ?", (task_id,)).fetchone()
            if row is None:
                raise ValueError(f"任务不存在: {task_id}")
            current = _task_from_row(row)
            new_title = title.strip() if title is not None else current["title"]
            if not new_title:
                raise ValueError("任务标题不能为空")
            new_detail = detail.strip() if detail is not None else current["detail"]
            new_priority = validate_priority(priority) if priority is not None else current["priority"]
            if clear_due:
                new_due = None
            elif due_date is not None:
                new_due = validate_due_date(due_date)
            else:
                new_due = current["due_date"]

            if clear_project:
                new_pid = None
            elif project_ref is not None:
                new_pid = self._resolve_project_id(conn, project_ref)
            else:
                new_pid = current["project_id"]

            new_status = validate_status(status) if status is not None else current["status"]
            completed_at = current["completed_at"]
            if new_status == "done" and current["status"] != "done":
                completed_at = local_today().isoformat()
            elif new_status != "done":
                completed_at = None

            conn.execute(
                """
                UPDATE tasks
                SET project_id = ?, title = ?, detail = ?, priority = ?, due_date = ?, status = ?, completed_at = ?
                WHERE id = ?
                """,
                (new_pid, new_title, new_detail, new_priority, new_due, new_status, completed_at, task_id),
            )
            updated = conn.execute(TASK_SELECT + " WHERE tasks.id = ?", (task_id,)).fetchone()
        assert updated is not None
        return _task_from_row(updated)

    def delete_task(self, task_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cur.rowcount > 0

    # --- Board & Weekly Queries ---

    def today_board(self, today_override: str | None = None) -> dict[str, Any]:
        day = local_today(today_override)
        day_text = day.isoformat()
        with self.connect() as conn:
            rows = conn.execute(TASK_SELECT + " ORDER BY tasks.created_at DESC, tasks.id DESC").fetchall()
            srow = conn.execute("SELECT value FROM settings WHERE key = 'snooze_until'").fetchone()
            snooze_until = str(srow["value"]) if srow else ""

        drafts: list[dict[str, Any]] = []
        overdue: list[dict[str, Any]] = []
        due_today: list[dict[str, Any]] = []
        in_progress: list[dict[str, Any]] = []
        later: list[dict[str, Any]] = []
        done_today: list[dict[str, Any]] = []

        for row in rows:
            task = _task_from_row(row)
            if task["status"] == "draft":
                drafts.append(task)
                continue
            if task["status"] == "done":
                if (task["completed_at"] or "")[:10] == day_text:
                    done_today.append(task)
                continue
            due = task["due_date"]
            if due is None:
                in_progress.append(task)
            elif due < day_text:
                overdue.append(task)
            elif due == day_text:
                due_today.append(task)
            else:
                later.append(task)

        drafts = sort_tasks(drafts)
        overdue = sort_tasks(overdue)
        due_today = sort_tasks(due_today)
        in_progress = sort_tasks(in_progress)
        later = sort_tasks(later)
        done_today = sort_tasks(done_today)

        remaining = len(overdue) + len(due_today) + len(in_progress)
        unconfirmed_total = len(drafts) + remaining

        return {
            "today": day_text,
            "drafts": drafts,
            "overdue": overdue,
            "due_today": due_today,
            "in_progress": in_progress,
            "later": later,
            "done_today": done_today,
            "counts": {
                "drafts": len(drafts),
                "overdue": len(overdue),
                "due_today": len(due_today),
                "in_progress": len(in_progress),
                "later": len(later),
                "done_today": len(done_today),
                "remaining": remaining,
                "unconfirmed_total": unconfirmed_total,
            },
            "needs_reminder": unconfirmed_total > 0,
            "snooze_until": snooze_until or None,
        }

    def weekly_report_data(
        self,
        *,
        preset: str = "this-week",
        start: str | None = None,
        end: str | None = None,
        include_incomplete: bool = False,
        today_override: str | None = None,
    ) -> dict[str, Any]:
        today = local_today(today_override)
        start_str, end_str = compute_weekly_range(preset, start, end, today)
        with self.connect() as conn:
            done_rows = conn.execute(
                TASK_SELECT
                + " WHERE tasks.status = 'done' AND substr(tasks.completed_at, 1, 10) BETWEEN ? AND ? "
                + " ORDER BY tasks.completed_at DESC, tasks.id DESC",
                (start_str, end_str),
            ).fetchall()
            incomplete_rows = (
                conn.execute(
                    TASK_SELECT + " WHERE tasks.status = 'todo' ORDER BY tasks.created_at DESC, tasks.id DESC"
                ).fetchall()
                if include_incomplete
                else []
            )
            prow = conn.execute("SELECT value FROM settings WHERE key = 'weekly_report_prompt'").fetchone()
            prompt = str(prow["value"]) if prow else ""

        done_tasks = [_task_from_row(r) for r in done_rows]
        incomplete_tasks = [_task_from_row(r) for r in incomplete_rows] if include_incomplete else None
        plain_text = format_plain_report(done_tasks, incomplete_tasks)
        return {
            "range": {"start": start_str, "end": end_str},
            "done_tasks": done_tasks,
            "incomplete_tasks": incomplete_tasks or [],
            "weekly_report_prompt": prompt,
            "plain_text": plain_text,
            "suggested_filename": f"weekly-report-{start_str}_{end_str}.txt",
        }
