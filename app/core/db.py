"""SQLite 建表与读写。登录后使用内存库，写入后加密落盘。"""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from app.core.crypto import CryptoError, decrypt_bytes, encrypt_bytes
from app.core.logging_setup import get_logger
from app.core.paths import vault_path, vaults_dir
from app.core.schemas import Priority, TaskStatus
from app.core.session import Session, SessionError, logout_session, require_session

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
LLM_LOG_KEEP = 50
AI_SOURCE_COLUMNS = (
    ("ai_source", "api"),
    ("ai_agent_id", ""),
    ("ai_agent_model", ""),
    ("ai_agent_effort", ""),
)
COMPLETED_DATE_LEN = 10
UNASSIGNED_PROJECT_NAME = "无项目"
TASK_FILES_MAX = 50
TASK_FILE_MANUAL = "manual"
VAULT_FS_RETRIES = 8
VAULT_FS_RETRY_S = 0.05

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    git_repo_path TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'medium',
    due_date TEXT,
    due_time TEXT,
    reminded_60 INTEGER NOT NULL DEFAULT 0,
    reminded_30 INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'todo',
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS account_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL DEFAULT '',
    llm_base_url TEXT NOT NULL DEFAULT '',
    llm_api_key TEXT NOT NULL DEFAULT '',
    llm_model TEXT NOT NULL DEFAULT '',
    llm_supports_vision INTEGER NOT NULL DEFAULT 0,
    weekly_report_prompt TEXT NOT NULL DEFAULT '',
    git_author_names TEXT NOT NULL DEFAULT '',
    git_author_emails TEXT NOT NULL DEFAULT '',
    summary_sent TEXT NOT NULL DEFAULT '',
    ai_source TEXT NOT NULL DEFAULT 'api',
    ai_agent_id TEXT NOT NULL DEFAULT '',
    ai_agent_model TEXT NOT NULL DEFAULT '',
    ai_agent_effort TEXT NOT NULL DEFAULT '',
    unassigned_folder_path TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS task_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    path TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    UNIQUE (task_id, path)
);
CREATE TABLE IF NOT EXISTS llm_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    base_url TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    error_summary TEXT NOT NULL DEFAULT ''
);
"""


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def local_today() -> date:
    return date.today()


def _new_memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    _ensure_project_columns(conn)
    _ensure_task_columns(conn)
    _ensure_account_settings_columns(conn)
    _migrate_completed_dates(conn)
    conn.execute(
        """
        INSERT OR IGNORE INTO account_settings (
            id, username, llm_base_url, llm_api_key, llm_model, llm_supports_vision,
            weekly_report_prompt, git_author_names, git_author_emails, summary_sent
        ) VALUES (1, '', '', '', '', 0, '', '', '', '')
        """
    )


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}


def _ensure_project_columns(conn: sqlite3.Connection) -> None:
    columns = _table_columns(conn, "projects")
    if "git_repo_path" not in columns:
        conn.execute(
            "ALTER TABLE projects ADD COLUMN git_repo_path TEXT NOT NULL DEFAULT ''"
        )


def _ensure_task_columns(conn: sqlite3.Connection) -> None:
    columns = _table_columns(conn, "tasks")
    if "due_time" not in columns:
        conn.execute("ALTER TABLE tasks ADD COLUMN due_time TEXT")
    if "reminded_60" not in columns:
        conn.execute(
            "ALTER TABLE tasks ADD COLUMN reminded_60 INTEGER NOT NULL DEFAULT 0"
        )
    if "reminded_30" not in columns:
        conn.execute(
            "ALTER TABLE tasks ADD COLUMN reminded_30 INTEGER NOT NULL DEFAULT 0"
        )


def _ensure_account_settings_columns(conn: sqlite3.Connection) -> None:
    columns = _table_columns(conn, "account_settings")
    if "username" not in columns:
        conn.execute(
            "ALTER TABLE account_settings ADD COLUMN username TEXT NOT NULL DEFAULT ''"
        )
    if "weekly_report_prompt" not in columns:
        conn.execute(
            "ALTER TABLE account_settings "
            "ADD COLUMN weekly_report_prompt TEXT NOT NULL DEFAULT ''"
        )
    if "git_author_names" not in columns:
        conn.execute(
            "ALTER TABLE account_settings "
            "ADD COLUMN git_author_names TEXT NOT NULL DEFAULT ''"
        )
    if "git_author_emails" not in columns:
        conn.execute(
            "ALTER TABLE account_settings "
            "ADD COLUMN git_author_emails TEXT NOT NULL DEFAULT ''"
        )
    if "summary_sent" not in columns:
        conn.execute(
            "ALTER TABLE account_settings "
            "ADD COLUMN summary_sent TEXT NOT NULL DEFAULT ''"
        )
    for name, default in AI_SOURCE_COLUMNS:
        if name not in columns:
            conn.execute(
                f"ALTER TABLE account_settings ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'"
            )
    if "unassigned_folder_path" not in columns:
        conn.execute(
            "ALTER TABLE account_settings "
            "ADD COLUMN unassigned_folder_path TEXT NOT NULL DEFAULT ''"
        )


def _migrate_completed_dates(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        UPDATE tasks
        SET completed_at = substr(completed_at, 1, ?)
        WHERE completed_at IS NOT NULL AND length(completed_at) > ?
        """,
        (COMPLETED_DATE_LEN, COMPLETED_DATE_LEN),
    )
    conn.execute(
        """
        UPDATE tasks
        SET completed_at = substr(created_at, 1, ?)
        WHERE status = 'done'
          AND (completed_at IS NULL OR completed_at = '')
        """,
        (COMPLETED_DATE_LEN,),
    )


def completed_date_text(value: str | None) -> str:
    return (value or "")[:COMPLETED_DATE_LEN]


def open_account_db(account_id: str, dek: bytes, *, create: bool) -> sqlite3.Connection:
    conn = _new_memory_conn()
    if create:
        init_schema(conn)
        conn.commit()
        return conn
    path = vault_path(account_id)
    try:
        vault = path.read_bytes()
    except OSError as exc:
        conn.close()
        raise SessionError("无法打开该账户的数据") from exc
    try:
        snapshot = decrypt_bytes(dek, vault, account_id)
        conn.deserialize(snapshot)
    except (CryptoError, sqlite3.Error) as exc:
        conn.close()
        raise SessionError("无法打开该账户的数据") from exc
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_schema(conn)
    conn.commit()
    return conn


def _replace_with_retry(tmp: Path, path: Path) -> None:
    last_error: OSError | None = None
    for _ in range(VAULT_FS_RETRIES):
        try:
            tmp.replace(path)
            return
        except OSError as exc:
            last_error = exc
            time.sleep(VAULT_FS_RETRY_S)
    assert last_error is not None
    raise last_error


def persist_session(session: Session) -> None:
    snapshot = session.conn.serialize()
    encrypted = encrypt_bytes(bytes(session.dek), snapshot, session.account_id)
    path = vault_path(session.account_id)
    tmp = path.with_suffix(".bin.tmp")
    try:
        tmp.write_bytes(encrypted)
        _replace_with_retry(tmp, path)
    except Exception:
        _remove_vault_tmp(tmp)
        raise


def cleanup_vault_tmp_files() -> None:
    """启动时清掉保险库目录里残留的加密临时文件。"""
    try:
        leftovers = list(vaults_dir().glob("*.bin.tmp"))
    except OSError:
        get_logger().exception("vault_tmp_scan_failed")
        return
    for tmp in leftovers:
        _remove_vault_tmp(tmp)


def _remove_vault_tmp(tmp: Path) -> None:
    last_error: OSError | None = None
    for _ in range(VAULT_FS_RETRIES):
        try:
            tmp.unlink(missing_ok=True)
            return
        except OSError as exc:
            last_error = exc
            time.sleep(VAULT_FS_RETRY_S)
    if last_error is not None:
        get_logger().error(
            "vault_tmp_cleanup_failed",
            exc_info=(type(last_error), last_error, last_error.__traceback__),
        )


def _apply_memory_snapshot(conn: sqlite3.Connection, snapshot: bytes) -> None:
    conn.deserialize(snapshot)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")


def _restore_session_from_vault(session: Session) -> None:
    """用磁盘上最后一份成功写入的保险库覆盖内存库。"""
    path = vault_path(session.account_id)
    vault = path.read_bytes()
    snapshot = decrypt_bytes(bytes(session.dek), vault, session.account_id)
    _apply_memory_snapshot(session.conn, snapshot)


def _restore_session_from_memory_snapshot(
    session: Session, rollback_snapshot: bytes
) -> bool:
    try:
        _apply_memory_snapshot(session.conn, rollback_snapshot)
    except sqlite3.Error:
        get_logger().exception("vault_snapshot_restore_failed")
        return False
    return True


def _discard_unrestored_session(session: Session) -> None:
    """回滚都失败时丢掉内存库，避免把未落盘内容再写进保险库。"""
    session.persist_on_close = False
    logout_session()


def _recover_after_persist_failure(session: Session, rollback_snapshot: bytes) -> None:
    _remove_vault_tmp(vault_path(session.account_id).with_suffix(".bin.tmp"))
    try:
        _restore_session_from_vault(session)
        return
    except (OSError, CryptoError, sqlite3.Error):
        get_logger().exception("vault_restore_after_persist_failed")
    if _restore_session_from_memory_snapshot(session, rollback_snapshot):
        return
    _discard_unrestored_session(session)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    session = require_session()
    with session.lock:
        conn = session.conn
        before = conn.total_changes
        rollback_snapshot = conn.serialize()
        committed = False
        try:
            yield conn
            conn.commit()
            committed = True
            if conn.total_changes != before:
                persist_session(session)
        except Exception:
            if committed:
                _recover_after_persist_failure(session, rollback_snapshot)
            else:
                conn.rollback()
            raise


def init_db() -> None:
    """兼容旧入口：账户库在登录后打开，这里不再创建全局数据库。"""
    return None


def _project_from_row(row: sqlite3.Row, open_count: int = 0) -> dict[str, Any]:
    git_repo_path = ""
    if "git_repo_path" in row.keys():
        git_repo_path = str(row["git_repo_path"] or "")
    return {
        "id": row["id"],
        "name": row["name"],
        "summary": row["summary"],
        "archived": bool(row["archived"]),
        "created_at": row["created_at"],
        "open_count": open_count,
        "git_repo_path": git_repo_path,
    }


def _optional_column(row: sqlite3.Row, name: str) -> Any:
    if name not in row.keys():
        return None
    return row[name]


def _due_time_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[:5]


def _task_from_row(row: sqlite3.Row) -> dict[str, Any]:
    due = row["due_date"]
    due_time = _due_time_text(_optional_column(row, "due_time"))
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "project_name": row["project_name"] if "project_name" in row.keys() else None,
        "title": row["title"],
        "detail": row["detail"],
        "priority": row["priority"],
        "due_date": date.fromisoformat(due) if due else None,
        "due_time": due_time if due else None,
        "status": row["status"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "reminded_60": bool(int(_optional_column(row, "reminded_60") or 0)),
        "reminded_30": bool(int(_optional_column(row, "reminded_30") or 0)),
    }


TASK_SELECT = """
SELECT tasks.*, projects.name AS project_name
FROM tasks
LEFT JOIN projects ON projects.id = tasks.project_id
"""


def list_projects(include_archived: bool = False) -> list[dict[str, Any]]:
    sql = """
    SELECT projects.*,
           COALESCE(SUM(CASE WHEN tasks.status = 'todo' THEN 1 ELSE 0 END), 0) AS open_count
    FROM projects
    LEFT JOIN tasks ON tasks.project_id = projects.id
    """
    if not include_archived:
        sql += " WHERE projects.archived = 0"
    sql += " GROUP BY projects.id ORDER BY projects.created_at DESC, projects.id DESC"
    with connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [_project_from_row(row, int(row["open_count"])) for row in rows]


def get_project(project_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            return None
        open_count = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id = ? AND status = 'todo'",
            (project_id,),
        ).fetchone()[0]
    return _project_from_row(row, int(open_count))


def create_project(name: str, summary: str, git_repo_path: str = "") -> dict[str, Any]:
    created = now_iso()
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO projects (name, summary, archived, created_at, git_repo_path)
            VALUES (?, ?, 0, ?, ?)
            """,
            (name, summary, created, git_repo_path or ""),
        )
        project_id = int(cur.lastrowid)
    project = get_project(project_id)
    assert project is not None
    return project


def update_project(project_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
    current = get_project(project_id)
    if current is None:
        return None
    name = fields.get("name", current["name"])
    summary = fields.get("summary", current["summary"])
    archived = current["archived"] if fields.get("archived") is None else bool(fields["archived"])
    git_repo_path = current.get("git_repo_path") or ""
    if "git_repo_path" in fields and fields["git_repo_path"] is not None:
        git_repo_path = str(fields["git_repo_path"] or "")
    with connect() as conn:
        conn.execute(
            """
            UPDATE projects
            SET name = ?, summary = ?, archived = ?, git_repo_path = ?
            WHERE id = ?
            """,
            (name, summary, int(archived), git_repo_path, project_id),
        )
    return get_project(project_id)


def delete_project(project_id: int) -> bool:
    with connect() as conn:
        conn.execute("UPDATE tasks SET project_id = NULL WHERE project_id = ?", (project_id,))
        cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        return cur.rowcount > 0


def _ensure_project(conn: sqlite3.Connection, project_id: int | None) -> None:
    if project_id is None:
        return
    row = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise ValueError("项目不存在")


def get_task(task_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(TASK_SELECT + " WHERE tasks.id = ?", (task_id,)).fetchone()
    return _task_from_row(row) if row else None


def list_tasks(
    project_id: int | None = None,
    status: TaskStatus | None = None,
    unassigned: bool = False,
) -> list[dict[str, Any]]:
    """列出任务；unassigned 为真时只返回未归入项目的任务。"""
    clauses: list[str] = []
    params: list[Any] = []
    if unassigned:
        clauses.append("tasks.project_id IS NULL")
    elif project_id is not None:
        clauses.append("tasks.project_id = ?")
        params.append(project_id)
    if status is not None:
        clauses.append("tasks.status = ?")
        params.append(status)
    sql = TASK_SELECT
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY tasks.created_at DESC, tasks.id DESC"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_task_from_row(row) for row in rows]


def create_task(
    title: str,
    detail: str,
    project_id: int | None,
    priority: Priority,
    due_date: date | None,
    due_time: str | None = None,
) -> dict[str, Any]:
    created = now_iso()
    due = due_date.isoformat() if due_date else None
    time_text = _due_time_text(due_time) if due else None
    if due_time and not due:
        raise ValueError("截止时间需要先填写截止日期")
    with connect() as conn:
        _ensure_project(conn, project_id)
        cur = conn.execute(
            """
            INSERT INTO tasks (
                project_id, title, detail, priority, due_date, due_time,
                reminded_60, reminded_30, status, created_at, completed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 0, 0, 'todo', ?, NULL)
            """,
            (project_id, title, detail, priority, due, time_text, created),
        )
        task_id = int(cur.lastrowid)
    task = get_task(task_id)
    assert task is not None
    return task


def update_task(task_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
    current = get_task(task_id)
    if current is None:
        return None

    title = fields["title"] if fields.get("title") is not None else current["title"]
    detail = fields["detail"] if fields.get("detail") is not None else current["detail"]
    priority = fields["priority"] if fields.get("priority") is not None else current["priority"]

    if fields.get("clear_project"):
        project_id = None
    elif "project_id" in fields and fields["project_id"] is not None:
        project_id = fields["project_id"]
    else:
        project_id = current["project_id"]

    due_date, due_time = _resolve_due_fields(current, fields)
    if due_time and due_date is None:
        raise ValueError("截止时间需要先填写截止日期")
    if due_date is None:
        due_time = None

    status = fields["status"] if fields.get("status") is not None else current["status"]
    completed_at = current["completed_at"]
    if status == "done" and current["status"] != "done":
        completed_at = local_today().isoformat()
    elif status == "todo":
        completed_at = None

    due = due_date.isoformat() if isinstance(due_date, date) else due_date
    schedule_changed = due_date != current["due_date"] or due_time != current.get("due_time")
    reminded_60 = 0 if schedule_changed else int(bool(current.get("reminded_60")))
    reminded_30 = 0 if schedule_changed else int(bool(current.get("reminded_30")))
    with connect() as conn:
        _ensure_project(conn, project_id)
        conn.execute(
            """
            UPDATE tasks
            SET project_id = ?, title = ?, detail = ?, priority = ?, due_date = ?,
                due_time = ?, reminded_60 = ?, reminded_30 = ?,
                status = ?, completed_at = ?
            WHERE id = ?
            """,
            (
                project_id,
                title,
                detail,
                priority,
                due,
                due_time,
                reminded_60,
                reminded_30,
                status,
                completed_at,
                task_id,
            ),
        )
    return get_task(task_id)


def _resolve_due_fields(
    current: dict[str, Any],
    fields: dict[str, Any],
) -> tuple[date | None, str | None]:
    if fields.get("clear_due_date"):
        return None, None
    if fields.get("due_date") is not None:
        due_date = fields["due_date"]
    else:
        due_date = current["due_date"]
    if fields.get("clear_due_time"):
        due_time = None
    elif "due_time" in fields:
        due_time = _due_time_text(fields.get("due_time"))
    else:
        due_time = current.get("due_time")
    return due_date, due_time


def delete_task(task_id: int) -> dict[str, Any] | None:
    current = get_task(task_id)
    if current is None:
        return None
    with connect() as conn:
        conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    return current


def restore_task(payload: dict[str, Any]) -> dict[str, Any]:
    due = payload["due_date"]
    due_text = due.isoformat() if isinstance(due, date) else due
    due_time = _due_time_text(payload.get("due_time")) if due_text else None
    with connect() as conn:
        _ensure_project(conn, payload.get("project_id"))
        conn.execute(
            """
            INSERT INTO tasks (
                id, project_id, title, detail, priority, due_date, due_time,
                reminded_60, reminded_30, status, created_at, completed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
            """,
            (
                payload["id"],
                payload.get("project_id"),
                payload["title"],
                payload.get("detail") or "",
                payload.get("priority") or "medium",
                due_text,
                due_time,
                payload.get("status") or "todo",
                payload.get("created_at") or now_iso(),
                payload.get("completed_at"),
            ),
        )
    task = get_task(int(payload["id"]))
    assert task is not None
    return task


def _sort_tasks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(item: dict[str, Any]) -> tuple:
        due = item["due_date"].isoformat() if item["due_date"] else "9999-99-99"
        due_time = item.get("due_time") or "99:99"
        return (PRIORITY_ORDER.get(item["priority"], 9), due, due_time, item["id"])

    return sorted(items, key=key)


def today_board(today: date | None = None) -> dict[str, Any]:
    day = today or local_today()
    day_text = day.isoformat()
    tasks = list_tasks()
    overdue: list[dict[str, Any]] = []
    due_today: list[dict[str, Any]] = []
    in_progress: list[dict[str, Any]] = []
    later: list[dict[str, Any]] = []
    done_today: list[dict[str, Any]] = []

    for task in tasks:
        if task["status"] == "done":
            completed = completed_date_text(task["completed_at"])
            if completed == day_text:
                done_today.append(task)
            continue
        due = task["due_date"]
        if due is None:
            in_progress.append(task)
        elif due < day:
            overdue.append(task)
        elif due == day:
            due_today.append(task)
        else:
            later.append(task)

    remaining = len(overdue) + len(due_today) + len(in_progress)
    return {
        "today": day,
        "remaining": remaining,
        "done_today_count": len(done_today),
        "overdue": _sort_tasks(overdue),
        "due_today": _sort_tasks(due_today),
        "in_progress": _sort_tasks(in_progress),
        "later": _sort_tasks(later),
        "done_today": _sort_tasks(done_today),
    }


def find_project_by_name(name: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM projects WHERE name = ? ORDER BY archived ASC, id DESC LIMIT 1",
            (name,),
        ).fetchone()
    return _project_from_row(row) if row else None


def import_draft(projects: list[dict[str, Any]]) -> dict[str, Any]:
    created_projects = 0
    created_tasks = 0
    with connect() as conn:
        for item in projects:
            existing_id = item.get("existing_id")
            name = item["name"]
            summary = item.get("summary") or ""
            if existing_id:
                row = conn.execute("SELECT id FROM projects WHERE id = ?", (existing_id,)).fetchone()
                if row is None:
                    raise ValueError("要并入的项目不存在")
                project_id = int(existing_id)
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
                        """
                        INSERT INTO projects (name, summary, archived, created_at, git_repo_path)
                        VALUES (?, ?, 0, ?, '')
                        """,
                        (name, summary, now_iso()),
                    )
                    project_id = int(cur.lastrowid)
                    created_projects += 1
            for task in item.get("tasks") or []:
                due = task.get("due_date")
                due_text = due.isoformat() if isinstance(due, date) else due
                due_time = _due_time_text(task.get("due_time")) if due_text else None
                conn.execute(
                    """
                    INSERT INTO tasks (
                        project_id, title, detail, priority, due_date, due_time,
                        reminded_60, reminded_30, status, created_at, completed_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 0, 0, 'todo', ?, NULL)
                    """,
                    (
                        project_id,
                        task["title"],
                        task.get("detail") or "",
                        task.get("priority") or "medium",
                        due_text,
                        due_time,
                        now_iso(),
                    ),
                )
                created_tasks += 1
    return {"created_projects": created_projects, "created_tasks": created_tasks}


def save_account_username(username: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE account_settings SET username = ? WHERE id = 1",
            (username,),
        )


def load_account_username() -> str:
    with connect() as conn:
        row = conn.execute(
            "SELECT username FROM account_settings WHERE id = 1"
        ).fetchone()
    if row is None:
        return ""
    return str(row["username"] or "")


def _normalize_dates(dates: list[str]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for item in dates:
        day = completed_date_text(str(item).strip())
        if len(day) != COMPLETED_DATE_LEN or day in seen:
            continue
        seen.add(day)
        unique.append(day)
    return unique


def _placeholders(count: int) -> str:
    return ",".join("?" for _ in range(count))


def _weekly_task_from_row(row: sqlite3.Row) -> dict[str, Any]:
    task = _task_from_row(row)
    project_name = str(task.get("project_name") or "").strip()
    task["project_name"] = project_name or UNASSIGNED_PROJECT_NAME
    task["completed_date"] = completed_date_text(task.get("completed_at"))
    return task


def list_completed_dates() -> list[dict[str, Any]]:
    sql = """
    SELECT substr(completed_at, 1, ?) AS day, COUNT(*) AS cnt
    FROM tasks
    WHERE status = 'done'
      AND completed_at IS NOT NULL
      AND completed_at != ''
    GROUP BY day
    ORDER BY day DESC
    """
    with connect() as conn:
        rows = conn.execute(sql, (COMPLETED_DATE_LEN,)).fetchall()
    return [
        {"date": str(row["day"]), "count": int(row["cnt"])}
        for row in rows
        if row["day"]
    ]


def list_completed_tasks_on_dates(dates: list[str]) -> list[dict[str, Any]]:
    days = _normalize_dates(dates)
    if not days:
        return []
    sql = (
        TASK_SELECT
        + " WHERE tasks.status = 'done'"
        + " AND substr(tasks.completed_at, 1, ?) IN ("
        + _placeholders(len(days))
        + ")"
        + " ORDER BY tasks.completed_at DESC, tasks.id DESC"
    )
    params: list[Any] = [COMPLETED_DATE_LEN, *days]
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return _attach_task_files([_weekly_task_from_row(row) for row in rows])


def list_incomplete_tasks() -> list[dict[str, Any]]:
    sql = TASK_SELECT + " WHERE tasks.status = 'todo' ORDER BY tasks.created_at DESC, tasks.id DESC"
    with connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [_weekly_task_from_row(row) for row in rows]


def get_tasks_by_ids(task_ids: list[int]) -> list[dict[str, Any]]:
    unique_ids: list[int] = []
    seen: set[int] = set()
    for item in task_ids:
        task_id = int(item)
        if task_id in seen:
            continue
        seen.add(task_id)
        unique_ids.append(task_id)
    if not unique_ids:
        return []
    sql = TASK_SELECT + " WHERE tasks.id IN (" + _placeholders(len(unique_ids)) + ")"
    with connect() as conn:
        rows = conn.execute(sql, unique_ids).fetchall()
    found = {int(row["id"]): _weekly_task_from_row(row) for row in rows}
    return _attach_task_files([found[task_id] for task_id in unique_ids if task_id in found])


def _task_file_from_row(row: sqlite3.Row) -> dict[str, Any]:
    path = str(row["path"])
    return {
        "id": int(row["id"]),
        "task_id": int(row["task_id"]),
        "path": path,
        "name": Path(path).name or path,
        "source": str(row["source"]),
    }


def _attach_task_files(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给周报用的任务补上关联文件列表。"""
    grouped = list_task_files_map([int(task["id"]) for task in tasks])
    for task in tasks:
        task["files"] = grouped.get(int(task["id"]), [])
    return tasks


def list_task_files_map(task_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """按任务 id 分组返回关联文件。"""
    ids = sorted({int(item) for item in task_ids})
    if not ids:
        return {}
    sql = (
        "SELECT * FROM task_files WHERE task_id IN ("
        + _placeholders(len(ids))
        + ") ORDER BY id"
    )
    with connect() as conn:
        rows = conn.execute(sql, ids).fetchall()
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        item = _task_file_from_row(row)
        grouped.setdefault(item["task_id"], []).append(item)
    return grouped


def list_task_files(task_id: int) -> list[dict[str, Any]]:
    """返回一个任务关联的文件。"""
    return list_task_files_map([task_id]).get(int(task_id), [])


def get_task_file(file_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM task_files WHERE id = ?", (int(file_id),)).fetchone()
    return _task_file_from_row(row) if row else None


def add_task_file(task_id: int, path: str, source: str) -> dict[str, Any] | None:
    """给任务挂一个文件；已存在时保留原记录，只把手动来源提升优先级。"""
    with connect() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM task_files WHERE task_id = ?", (int(task_id),)
        ).fetchone()[0]
        existing = conn.execute(
            "SELECT id FROM task_files WHERE task_id = ? AND path = ?",
            (int(task_id), path),
        ).fetchone()
        if existing is None and int(count) >= TASK_FILES_MAX:
            return None
        if existing is None:
            conn.execute(
                "INSERT INTO task_files (task_id, path, source, created_at) VALUES (?, ?, ?, ?)",
                (int(task_id), path, source, now_iso()),
            )
        elif source == TASK_FILE_MANUAL:
            conn.execute(
                "UPDATE task_files SET source = ? WHERE id = ?",
                (source, int(existing["id"])),
            )
        row = conn.execute(
            "SELECT * FROM task_files WHERE task_id = ? AND path = ?",
            (int(task_id), path),
        ).fetchone()
    return _task_file_from_row(row) if row else None


def remove_task_file(task_id: int, file_id: int) -> bool:
    """只删除记录，不动磁盘文件。"""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM task_files WHERE id = ? AND task_id = ?",
            (int(file_id), int(task_id)),
        )
        return cur.rowcount > 0


def list_done_task_file_paths() -> set[str]:
    """已完成任务关联的全部文件路径，用来避免在文件夹列表里重复出现。"""
    sql = """
    SELECT task_files.path FROM task_files
    JOIN tasks ON tasks.id = task_files.task_id
    WHERE tasks.status = 'done'
    """
    with connect() as conn:
        rows = conn.execute(sql).fetchall()
    return {str(row["path"]) for row in rows}


def load_unassigned_folder() -> str:
    """“无项目”分组关联的文件夹路径。"""
    with connect() as conn:
        row = conn.execute(
            "SELECT unassigned_folder_path FROM account_settings WHERE id = 1"
        ).fetchone()
    if row is None:
        return ""
    return str(row["unassigned_folder_path"] or "")


def save_unassigned_folder(path: str) -> str:
    text = str(path or "")
    with connect() as conn:
        conn.execute(
            "UPDATE account_settings SET unassigned_folder_path = ? WHERE id = 1",
            (text,),
        )
    return text


def list_git_bound_projects() -> list[dict[str, Any]]:
    """返回已绑定本地 Git 路径的项目，含已归档项目。"""
    sql = """
    SELECT projects.*,
           COALESCE(SUM(CASE WHEN tasks.status = 'todo' THEN 1 ELSE 0 END), 0) AS open_count
    FROM projects
    LEFT JOIN tasks ON tasks.project_id = projects.id
    WHERE projects.git_repo_path IS NOT NULL AND projects.git_repo_path != ''
    GROUP BY projects.id
    ORDER BY projects.created_at DESC, projects.id DESC
    """
    with connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [_project_from_row(row, int(row["open_count"])) for row in rows]


def load_git_author_settings() -> dict[str, str]:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT git_author_names, git_author_emails
            FROM account_settings WHERE id = 1
            """
        ).fetchone()
    if row is None:
        return {"git_author_names": "", "git_author_emails": ""}
    return {
        "git_author_names": str(row["git_author_names"] or ""),
        "git_author_emails": str(row["git_author_emails"] or ""),
    }


def save_git_author_settings(names: str, emails: str) -> dict[str, str]:
    payload = {
        "git_author_names": str(names or ""),
        "git_author_emails": str(emails or ""),
    }
    with connect() as conn:
        conn.execute(
            """
            UPDATE account_settings
            SET git_author_names = ?, git_author_emails = ?
            WHERE id = 1
            """,
            (payload["git_author_names"], payload["git_author_emails"]),
        )
    return payload


def load_ai_source_settings() -> dict[str, str]:
    """读取智能录入与周报的生成方式及所选本机 Agent。"""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT ai_source, ai_agent_id, ai_agent_model, ai_agent_effort
            FROM account_settings WHERE id = 1
            """
        ).fetchone()
    if row is None:
        return {"ai_source": "api", "ai_agent_id": "", "ai_agent_model": "", "ai_agent_effort": ""}
    return {
        "ai_source": str(row["ai_source"] or "api"),
        "ai_agent_id": str(row["ai_agent_id"] or ""),
        "ai_agent_model": str(row["ai_agent_model"] or ""),
        "ai_agent_effort": str(row["ai_agent_effort"] or ""),
    }


def save_ai_source_settings(
    source: str,
    agent_id: str,
    model: str,
    effort: str,
) -> None:
    """保存生成方式及所选本机 Agent。"""
    with connect() as conn:
        conn.execute(
            """
            UPDATE account_settings
            SET ai_source = ?, ai_agent_id = ?, ai_agent_model = ?, ai_agent_effort = ?
            WHERE id = 1
            """,
            (source, agent_id, model, effort),
        )


def load_summary_sent() -> str:
    """返回最近一次已处理的汇总提醒时段标记。"""
    with connect() as conn:
        row = conn.execute(
            "SELECT summary_sent FROM account_settings WHERE id = 1"
        ).fetchone()
    if row is None:
        return ""
    return str(row["summary_sent"] or "")


def save_summary_sent(key: str) -> None:
    """记下某个汇总提醒时段已经处理过。"""
    with connect() as conn:
        conn.execute(
            "UPDATE account_settings SET summary_sent = ? WHERE id = 1",
            (str(key or ""),),
        )


def load_weekly_report_prompt() -> str:
    with connect() as conn:
        row = conn.execute(
            "SELECT weekly_report_prompt FROM account_settings WHERE id = 1"
        ).fetchone()
    if row is None:
        return ""
    return str(row["weekly_report_prompt"] or "")


def save_weekly_report_prompt(prompt: str) -> str:
    text = str(prompt or "")
    with connect() as conn:
        conn.execute(
            "UPDATE account_settings SET weekly_report_prompt = ? WHERE id = 1",
            (text,),
        )
    return text


def append_llm_log(
    base_url: str,
    model: str,
    status: str,
    error_summary: str = "",
) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO llm_logs (created_at, base_url, model, status, error_summary)
            VALUES (?, ?, ?, ?, ?)
            """,
            (now_iso(), base_url, model, status, error_summary),
        )
        conn.execute(
            """
            DELETE FROM llm_logs
            WHERE id NOT IN (
                SELECT id FROM llm_logs ORDER BY id DESC LIMIT ?
            )
            """,
            (LLM_LOG_KEEP,),
        )


def mark_due_reminded(task_id: int, *, slot: int) -> None:
    """把任务的截止提醒档标记为已处理。"""
    if slot == 30:
        sql = "UPDATE tasks SET reminded_60 = 1, reminded_30 = 1 WHERE id = ?"
    elif slot == 60:
        sql = "UPDATE tasks SET reminded_60 = 1 WHERE id = ?"
    else:
        raise ValueError("提醒档无效")
    with connect() as conn:
        conn.execute(sql, (int(task_id),))


def list_llm_logs() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, created_at, base_url, model, status, error_summary
            FROM llm_logs
            ORDER BY id DESC
            """
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "created_at": row["created_at"],
            "base_url": row["base_url"],
            "model": row["model"],
            "status": row["status"],
            "error_summary": row["error_summary"],
        }
        for row in rows
    ]
