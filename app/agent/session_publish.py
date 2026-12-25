"""把桌宠派发留下的 Claude / WorkBuddy 会话登记到对方自己的列表。"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import time
from pathlib import Path

from app.core.logging_setup import get_logger

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,80}$")
SESSION_TITLE_MAX = 80
SDK_ENTRYPOINT = "sdk-cli"
CLI_ENTRYPOINT = "cli"
WORKBUDDY_STATUS = "completed"
WORKBUDDY_TRANSPORT = "local"
WORKBUDDY_MODE = "craft"
SQLITE_TIMEOUT_S = 2.0
SQLITE_RETRY_LIMIT = 3
SQLITE_RETRY_DELAY_S = 0.2
USER_DIR_PREFIX = "user-"
USER_DIR_SUFFIX = "-personal"


def clip_session_title(text: str) -> str:
    """把任务标题或提示词首行收成会话名。"""
    line = str(text or "").strip().splitlines()
    title = line[0].strip() if line else ""
    return title[:SESSION_TITLE_MAX]


def valid_session_id(session_id: str) -> bool:
    """会话 id 只允许安全字符，避免写进命令或链接时被注入。"""
    return bool(SESSION_ID_RE.fullmatch(str(session_id or "").strip()))


def session_id_from_payload(payload: dict[str, object]) -> str:
    """从一条 stream-json 事件里取出 session id。"""
    for key in ("session_id", "sessionId"):
        value = str(payload.get(key) or "").strip()
        if valid_session_id(value):
            return value
    return ""


def session_id_from_line(line: str) -> str:
    """从一行 JSON 输出里取出 session id。"""
    raw = str(line or "").strip()
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    return session_id_from_payload(payload)


def find_transcript(roots: list[Path], session_id: str) -> Path | None:
    """在各项目目录里查找指定会话的 jsonl。"""
    if not valid_session_id(session_id):
        return None
    name = f"{session_id}.jsonl"
    for root in roots:
        found = _transcript_in_root(root, name)
        if found is not None:
            return found
    return None


def find_recent_session_id(roots: list[Path], started_at: float) -> str:
    """流里没有 session id 时，取启动之后新写出的最新会话文件名。"""
    newest: Path | None = None
    newest_mtime = started_at
    for root in roots:
        candidate, mtime = _newest_transcript(root, started_at)
        if candidate is None or mtime < newest_mtime:
            continue
        newest = candidate
        newest_mtime = mtime
    if newest is None:
        return ""
    session_id = newest.stem
    return session_id if valid_session_id(session_id) else ""


def reveal_claude_transcript(home: Path, session_id: str) -> bool:
    """把 Claude 无头会话的 entrypoint 改成 cli，使其出现在 /resume 列表。"""
    path = find_transcript([home / ".claude" / "projects"], session_id)
    if path is None:
        return False
    return _rewrite_claude_entrypoint(path)


def publish_workbuddy_session(
    home: Path,
    cwd: str,
    session_id: str,
    title: str,
) -> bool:
    """把 WorkBuddy 会话复制到桌面端目录，并写入 sessions 索引。"""
    source = find_transcript(_workbuddy_transcript_roots(home), session_id)
    if source is None:
        return False
    copied = _copy_workbuddy_transcript(home, cwd, session_id, source)
    indexed = _insert_workbuddy_index(home, cwd, session_id, title, copied)
    return copied is not None and indexed


def _transcript_in_root(root: Path, name: str) -> Path | None:
    if not root.is_dir():
        return None
    direct = root / name
    if direct.is_file():
        return direct
    try:
        matches = list(root.glob(f"*/{name}"))
    except OSError:
        get_logger().error("agent_session_scan_failed")
        return None
    for item in matches:
        if item.is_file():
            return item
    return None


def _newest_transcript(root: Path, started_at: float) -> tuple[Path | None, float]:
    newest: Path | None = None
    newest_mtime = started_at
    if not root.is_dir():
        return None, newest_mtime
    try:
        files = list(root.glob("*/*.jsonl"))
    except OSError:
        get_logger().error("agent_session_scan_failed")
        return None, newest_mtime
    for item in files:
        stamp = _mtime(item)
        if stamp < started_at or stamp < newest_mtime:
            continue
        newest = item
        newest_mtime = stamp
    return newest, newest_mtime


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _rewrite_claude_entrypoint(path: Path) -> bool:
    try:
        original = path.read_text(encoding="utf-8")
    except OSError:
        get_logger().error("claude_session_read_failed")
        return False
    rewritten, changed = _rewrite_entrypoint_lines(original)
    if not changed:
        return True
    try:
        path.write_text(rewritten, encoding="utf-8")
    except OSError:
        get_logger().error("claude_session_write_failed")
        return False
    return True


def _rewrite_entrypoint_lines(original: str) -> tuple[str, bool]:
    lines = original.splitlines()
    changed = False
    out: list[str] = []
    for line in lines:
        updated = _rewrite_entrypoint_line(line)
        if updated != line:
            changed = True
        out.append(updated)
    text = "\n".join(out)
    if original.endswith("\n"):
        text += "\n"
    return text, changed


def _rewrite_entrypoint_line(line: str) -> str:
    raw = line.strip()
    if not raw:
        return line
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return line
    if not isinstance(payload, dict):
        return line
    if payload.get("entrypoint") != SDK_ENTRYPOINT:
        return line
    payload["entrypoint"] = CLI_ENTRYPOINT
    return json.dumps(payload, ensure_ascii=False)


def _workbuddy_transcript_roots(home: Path) -> list[Path]:
    return [home / ".codebuddy" / "projects", home / ".workbuddy" / "projects"]


def _copy_workbuddy_transcript(
    home: Path,
    cwd: str,
    session_id: str,
    source: Path,
) -> Path | None:
    dest_dir = home / ".workbuddy" / "projects" / _transcript_folder(cwd, source)
    dest = dest_dir / f"{session_id}.jsonl"
    if dest.is_file():
        return dest
    try:
        if source.resolve() == dest.resolve():
            return source
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
    except OSError:
        get_logger().error("workbuddy_session_copy_failed")
        return None
    return dest


def _transcript_folder(cwd: str, source: Path) -> str:
    folder = source.parent.name.strip()
    if folder and folder not in {".", ".."}:
        return folder
    text = str(cwd or "").strip() or "workspace"
    return text.replace(":", "").replace("\\", "-").replace("/", "-")


def _insert_workbuddy_index(
    home: Path,
    cwd: str,
    session_id: str,
    title: str,
    transcript: Path | None,
) -> bool:
    db_path = home / ".workbuddy" / "workbuddy.db"
    if transcript is None or not db_path.is_file():
        return False
    user_id = _workbuddy_user_id(home, db_path)
    if not user_id:
        get_logger().error("workbuddy_session_user_missing")
        return False
    size = _file_size(transcript)
    return _write_workbuddy_rows(db_path, cwd, session_id, title, user_id, size)


def _workbuddy_user_id(home: Path, db_path: Path) -> str:
    found = _user_id_from_db(db_path)
    if found:
        return found
    return _user_id_from_storage(home / ".workbuddy" / "storage")


def _user_id_from_db(db_path: Path) -> str:
    try:
        with sqlite3.connect(db_path, timeout=SQLITE_TIMEOUT_S) as conn:
            row = conn.execute(
                "SELECT user_id FROM sessions WHERE user_id != '' LIMIT 1"
            ).fetchone()
    except sqlite3.Error:
        get_logger().error("workbuddy_session_user_query_failed")
        return ""
    if not row:
        return ""
    return str(row[0] or "").strip()


def _user_id_from_storage(storage: Path) -> str:
    if not storage.is_dir():
        return ""
    try:
        items = list(storage.iterdir())
    except OSError:
        return ""
    for item in items:
        name = item.name
        if name.startswith(USER_DIR_PREFIX) and name.endswith(USER_DIR_SUFFIX):
            return name[len(USER_DIR_PREFIX) : -len(USER_DIR_SUFFIX)]
    return ""


def _file_size(path: Path) -> int:
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def _write_workbuddy_rows(
    db_path: Path,
    cwd: str,
    session_id: str,
    title: str,
    user_id: str,
    size: int,
) -> bool:
    now_ms = int(time.time() * 1000)
    posix_cwd = str(Path(cwd)).replace("\\", "/")
    for _attempt in range(SQLITE_RETRY_LIMIT):
        try:
            _insert_session_rows(
                db_path, session_id, posix_cwd, user_id, title, now_ms, size
            )
            return True
        except sqlite3.Error:
            time.sleep(SQLITE_RETRY_DELAY_S)
    get_logger().error("workbuddy_session_index_failed")
    return False


def _insert_session_rows(
    db_path: Path,
    session_id: str,
    cwd: str,
    user_id: str,
    title: str,
    now_ms: int,
    size: int,
) -> None:
    with sqlite3.connect(db_path, timeout=SQLITE_TIMEOUT_S) as conn:
        existing = conn.execute(
            "SELECT id FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if existing:
            return
        conn.execute(
            """
            INSERT INTO sessions (
                id, cwd, user_id, title, status, created_at, updated_at,
                last_activity_at, source_mode, mode, transport
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                cwd,
                user_id,
                clip_session_title(title) or session_id,
                WORKBUDDY_STATUS,
                now_ms,
                now_ms,
                now_ms,
                WORKBUDDY_MODE,
                WORKBUDDY_MODE,
                WORKBUDDY_TRANSPORT,
            ),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO session_usage (session_id, used, size, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (session_id, 0, size, now_ms),
        )
        conn.commit()
