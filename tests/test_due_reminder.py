"""截止前 1 小时 / 半小时提醒的窗口、补提醒和去重。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from app.core.db import connect
from app.due.reminder import (
    SLOT_HALF_HOUR,
    SLOT_HOUR,
    acknowledge_reminder,
    collect_pending_reminders,
    due_datetime,
    pending_slot,
    remaining_label,
    reminder_message,
)
from app.core.session import logout_session


def test_missing_due_time_defaults_to_end_of_day() -> None:
    due_at = due_datetime(date(2026, 12, 25), None)
    assert due_at == datetime(2026, 12, 25, 23, 59)


def test_remaining_label_uses_hour_half_and_minutes() -> None:
    assert remaining_label(60 * 60) == "1小时"
    assert remaining_label(30 * 60) == "半小时"
    assert remaining_label(45 * 60) == "45分钟"
    assert remaining_label(90) == "2分钟"


def test_reminder_message_asks_to_do_the_task() -> None:
    assert reminder_message("写周报", 60 * 60) == "写周报还有1小时，记得做"
    assert reminder_message("写周报", 30 * 60) == "写周报还有半小时，记得做"


def test_pending_slot_hour_and_half_hour_windows() -> None:
    due = date(2026, 12, 25)
    task = {
        "status": "todo",
        "due_date": due,
        "due_time": "15:00",
        "reminded_60": False,
        "reminded_30": False,
    }
    assert pending_slot(task, datetime(2026, 12, 25, 13, 59)) is None
    assert pending_slot(task, datetime(2026, 12, 25, 14, 0)) == SLOT_HOUR
    assert pending_slot(task, datetime(2026, 12, 25, 14, 20)) == SLOT_HOUR
    assert pending_slot(task, datetime(2026, 12, 25, 14, 30)) == SLOT_HALF_HOUR
    assert pending_slot(task, datetime(2026, 12, 25, 14, 50)) == SLOT_HALF_HOUR
    assert pending_slot(task, datetime(2026, 12, 25, 15, 0)) is None


def test_pending_slot_skips_done_and_undated_tasks() -> None:
    now = datetime(2026, 12, 25, 14, 10)
    done = {
        "status": "done",
        "due_date": date(2026, 12, 25),
        "due_time": "15:00",
        "reminded_60": False,
        "reminded_30": False,
    }
    undated = {
        "status": "todo",
        "due_date": None,
        "due_time": None,
        "reminded_60": False,
        "reminded_30": False,
    }
    assert pending_slot(done, now) is None
    assert pending_slot(undated, now) is None


def _due_after(minutes: int) -> datetime:
    return datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=minutes)


def test_collect_catch_up_uses_nearer_slot_only(client) -> None:
    due_clock = _due_after(20)
    created = client.post(
        "/api/tasks",
        json={
            "title": "补提醒",
            "due_date": due_clock.date().isoformat(),
            "due_time": due_clock.strftime("%H:%M"),
        },
    ).json()
    now = due_clock - timedelta(minutes=20)
    pending = collect_pending_reminders(now)
    assert [item.task_id for item in pending] == [created["id"]]
    assert pending[0].slot == SLOT_HALF_HOUR
    acknowledge_reminder(created["id"], SLOT_HALF_HOUR)
    assert collect_pending_reminders(now) == []


def test_collect_hour_slot_and_dedup(client) -> None:
    due_clock = _due_after(45)
    created = client.post(
        "/api/tasks",
        json={
            "title": "写周报",
            "due_date": due_clock.date().isoformat(),
            "due_time": due_clock.strftime("%H:%M"),
        },
    ).json()
    now = due_clock - timedelta(minutes=45)
    pending = collect_pending_reminders(now)
    assert len(pending) == 1
    assert pending[0].slot == SLOT_HOUR
    assert pending[0].message == "写周报还有45分钟，记得做"
    acknowledge_reminder(created["id"], SLOT_HOUR)
    assert collect_pending_reminders(now) == []
    later = collect_pending_reminders(due_clock - timedelta(minutes=20))
    assert len(later) == 1
    assert later[0].slot == SLOT_HALF_HOUR


def test_reschedule_resets_reminder_flags(client) -> None:
    due_clock = _due_after(45)
    created = client.post(
        "/api/tasks",
        json={
            "title": "改期",
            "due_date": due_clock.date().isoformat(),
            "due_time": due_clock.strftime("%H:%M"),
        },
    ).json()
    acknowledge_reminder(created["id"], SLOT_HOUR)
    now = due_clock - timedelta(minutes=45)
    assert collect_pending_reminders(now) == []
    new_due = due_clock + timedelta(hours=1)
    client.patch(
        f"/api/tasks/{created['id']}",
        json={"due_date": new_due.date().isoformat(), "due_time": new_due.strftime("%H:%M")},
    )
    pending = collect_pending_reminders(new_due - timedelta(minutes=45))
    assert len(pending) == 1
    assert pending[0].slot == SLOT_HOUR


def test_collect_skips_when_logged_out(client) -> None:
    today = date.today().isoformat()
    client.post("/api/tasks", json={"title": "登录后才提醒", "due_date": today, "due_time": "18:00"})
    logout_session()
    assert collect_pending_reminders(datetime.now()) == []


def test_pending_slot_skips_invalid_due_time() -> None:
    task = {
        "id": 9,
        "status": "todo",
        "due_date": date(2026, 12, 25),
        "due_time": "25:99",
        "reminded_60": False,
        "reminded_30": False,
    }
    assert pending_slot(task, datetime(2026, 12, 25, 14, 10)) is None


def test_collect_skips_invalid_due_time_and_keeps_valid(client) -> None:
    due_clock = _due_after(45)
    good = client.post(
        "/api/tasks",
        json={
            "title": "合法提醒",
            "due_date": due_clock.date().isoformat(),
            "due_time": due_clock.strftime("%H:%M"),
        },
    ).json()
    bad = client.post(
        "/api/tasks",
        json={
            "title": "非法时间",
            "due_date": due_clock.date().isoformat(),
            "due_time": due_clock.strftime("%H:%M"),
        },
    ).json()
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET due_time = ? WHERE id = ?",
            ("25:99", bad["id"]),
        )
    pending = collect_pending_reminders(due_clock - timedelta(minutes=45))
    assert [item.task_id for item in pending] == [good["id"]]
