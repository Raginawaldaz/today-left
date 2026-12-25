"""11:30 和 17:30 汇总提醒的时段、文案和去重。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from app.core import db
from app.core.session import logout_session
from app.due.summary import (
    acknowledge_summary,
    collect_pending_summary,
    current_slot_key,
    summary_message,
)


def _at(hour: int, minute: int, day: date | None = None) -> datetime:
    return datetime.combine(day or date.today(), datetime.min.time()).replace(
        hour=hour, minute=minute
    )


def test_slot_key_boundaries() -> None:
    day = date(2026, 12, 25)
    assert current_slot_key(_at(11, 29, day)) is None
    assert current_slot_key(_at(11, 30, day)) == "2026-12-25 11:30"
    assert current_slot_key(_at(17, 29, day)) == "2026-12-25 11:30"
    assert current_slot_key(_at(17, 30, day)) == "2026-12-25 17:30"
    assert current_slot_key(_at(23, 59, day)) == "2026-12-25 17:30"


def test_summary_message_lists_two_titles_and_overdue() -> None:
    board = {
        "overdue": [{"title": "补交材料"}],
        "due_today": [{"title": "写一份非常非常长的周报标题"}],
        "in_progress": [{"title": "第三件"}],
    }
    assert summary_message(board) == "今天还差 3 件（逾期 1）：补交材料、写一份非常非常长的… 等"


def test_summary_message_without_more_suffix() -> None:
    board = {"overdue": [], "due_today": [{"title": "写周报"}], "in_progress": []}
    assert summary_message(board) == "今天还差 1 件：写周报"
    assert summary_message({"overdue": [], "due_today": [], "in_progress": []}) is None


def test_collect_returns_summary_once_per_slot(client) -> None:
    today = date.today().isoformat()
    client.post("/api/tasks", json={"title": "写周报", "due_date": today})
    pending = collect_pending_summary(_at(12, 0))
    assert pending is not None
    assert pending.key == f"{today} 11:30"
    assert pending.message == "今天还差 1 件：写周报"
    acknowledge_summary(pending.key)
    assert collect_pending_summary(_at(12, 5)) is None
    afternoon = collect_pending_summary(_at(18, 0))
    assert afternoon is not None
    assert afternoon.key == f"{today} 17:30"


def test_collect_before_first_slot_is_none(client) -> None:
    client.post("/api/tasks", json={"title": "写周报", "due_date": date.today().isoformat()})
    assert collect_pending_summary(_at(9, 0)) is None


def test_collect_next_day_reminds_again(client) -> None:
    today = date.today()
    client.post("/api/tasks", json={"title": "写周报", "due_date": today.isoformat()})
    acknowledge_summary(f"{today.isoformat()} 17:30")
    tomorrow = today + timedelta(days=1)
    pending = collect_pending_summary(_at(12, 0, tomorrow))
    assert pending is not None
    assert pending.key == f"{tomorrow.isoformat()} 11:30"


def test_collect_without_tasks_marks_slot_silently(client) -> None:
    today = date.today().isoformat()
    assert collect_pending_summary(_at(12, 0)) is None
    assert db.load_summary_sent() == f"{today} 11:30"
    client.post("/api/tasks", json={"title": "后来加的", "due_date": today})
    assert collect_pending_summary(_at(12, 1)) is None


def test_collect_ignores_later_tasks(client) -> None:
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    client.post("/api/tasks", json={"title": "以后再做", "due_date": tomorrow})
    assert collect_pending_summary(_at(12, 0)) is None


def test_collect_skips_when_logged_out(client) -> None:
    client.post("/api/tasks", json={"title": "登录后才提醒", "due_date": date.today().isoformat()})
    logout_session()
    assert collect_pending_summary(_at(12, 0)) is None


def test_old_vault_without_column_gets_summary_column(client) -> None:
    from app.core.session import require_session

    session = require_session()
    session.conn.execute("ALTER TABLE account_settings DROP COLUMN summary_sent")
    db.init_schema(session.conn)
    assert db.load_summary_sent() == ""
