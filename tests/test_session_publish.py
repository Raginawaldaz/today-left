"""Claude / WorkBuddy 会话登记与打开，不碰真实用户目录。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.agent.claude_cli import ClaudeCliHarness
from app.agent.job import job_snapshot, reset_job_runner_for_tests, start_job
from app.agent.registry import set_harnesses_for_tests
from app.agent.session_publish import (
    clip_session_title,
    publish_workbuddy_session,
    reveal_claude_transcript,
    session_id_from_line,
    valid_session_id,
)
from app.agent.workbuddy import WorkBuddyHarness
from app.pet.card import PetCardApi
from tests.fakes import FakeHarness
from tests.test_agent_job import _wait_done


SESSION_ID = "47676ff2-cc0d-4228-b281-44d8f94c351f"
WB_SESSION_ID = "01a2ac09-c076-763f-b4a9-e1c8d27ad1b4"


def test_clip_session_title_uses_first_line() -> None:
    assert clip_session_title("  修首页\n第二行") == "修首页"
    assert valid_session_id(SESSION_ID) is True
    assert valid_session_id("../etc") is False
    assert session_id_from_line('{"sessionId":"abc"}') == ""


def test_reveal_claude_transcript_marks_cli(tmp_path) -> None:
    folder = tmp_path / ".claude" / "projects" / "D--Desktop"
    folder.mkdir(parents=True)
    path = folder / f"{SESSION_ID}.jsonl"
    path.write_text(
        json.dumps({"entrypoint": "sdk-cli", "sessionId": SESSION_ID}) + "\n",
        encoding="utf-8",
    )
    assert reveal_claude_transcript(tmp_path, SESSION_ID) is True
    payload = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert payload["entrypoint"] == "cli"
    assert payload["sessionId"] == SESSION_ID


def test_publish_workbuddy_session_copies_and_indexes(tmp_path) -> None:
    source_dir = tmp_path / ".codebuddy" / "projects" / "d-Desktop"
    source_dir.mkdir(parents=True)
    source = source_dir / f"{WB_SESSION_ID}.jsonl"
    source.write_text('{"sessionId":"%s"}\n' % WB_SESSION_ID, encoding="utf-8")
    db_path = tmp_path / ".workbuddy" / "workbuddy.db"
    db_path.parent.mkdir(parents=True)
    _create_workbuddy_db(db_path)
    cwd = str(tmp_path / "Desktop")
    Path(cwd).mkdir()
    assert publish_workbuddy_session(tmp_path, cwd, WB_SESSION_ID, "桌面报告") is True
    copied = tmp_path / ".workbuddy" / "projects" / "d-Desktop" / f"{WB_SESSION_ID}.jsonl"
    assert copied.is_file()
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT title, status, transport FROM sessions WHERE id = ?",
            (WB_SESSION_ID,),
        ).fetchone()
        usage = conn.execute(
            "SELECT session_id FROM session_usage WHERE session_id = ?",
            (WB_SESSION_ID,),
        ).fetchone()
    assert row == ("桌面报告", "completed", "local")
    assert usage is not None


def test_fake_job_cannot_open_session(tmp_path) -> None:
    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness(result="汇报完成")])
    start_job("fake", "做事", str(tmp_path))
    snap = _wait_done()
    assert snap["can_open_session"] is False
    api = PetCardApi(lambda: None, lambda: None, lambda: None)
    opened = api.open_agent_session()
    assert opened["ok"] is False
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_claude_and_workbuddy_support_open() -> None:
    assert ClaudeCliHarness().supports_session_open() is True
    assert WorkBuddyHarness().supports_session_open() is True
    assert FakeHarness().supports_session_open() is False
    assert job_snapshot()["can_open_session"] in {True, False}


def _create_workbuddy_db(path: Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                cwd TEXT NOT NULL,
                user_id TEXT NOT NULL,
                title TEXT,
                status TEXT NOT NULL DEFAULT 'Pending',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                last_activity_at INTEGER,
                source_mode TEXT,
                mode TEXT,
                transport TEXT NOT NULL DEFAULT 'local'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE session_usage (
                session_id TEXT PRIMARY KEY,
                used INTEGER NOT NULL,
                size INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO sessions (
                id, cwd, user_id, title, status, created_at, updated_at, transport
            ) VALUES ('existing', 'D:/tmp', 'user-1', '旧会话', 'completed', 1, 1, 'local')
            """
        )
        conn.commit()
