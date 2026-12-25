"""桌宠快照、勾选完成与未登录保护。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.session import logout_session
from app.pet import service
from app.pet.service import PetAccessError


def test_snapshot_requires_login(raw_client) -> None:
    with pytest.raises(PetAccessError, match="请先登录"):
        service.pet_snapshot()
    public = service.pet_public_snapshot()
    assert public == {"logged_in": False, "detail": "请先登录"}
    assert "overdue" not in public
    assert "due_today" not in public


def test_snapshot_groups_and_empty_drafts(client) -> None:
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    client.post("/api/tasks", json={"title": "逾期事项", "due_date": yesterday})
    client.post("/api/tasks", json={"title": "今日事项", "due_date": today.isoformat()})
    client.post("/api/tasks", json={"title": "进行中事项"})
    client.post("/api/tasks", json={"title": "以后事项", "due_date": tomorrow})
    done = client.post("/api/tasks", json={"title": "今天做完"}).json()
    client.patch(f"/api/tasks/{done['id']}", json={"status": "done"})

    board = service.pet_snapshot()
    assert board["logged_in"] is True
    assert board["today"] == today.isoformat()
    assert board["drafts"] == []
    assert [item["title"] for item in board["overdue"]] == ["逾期事项"]
    assert [item["title"] for item in board["due_today"]] == ["今日事项"]
    assert [item["title"] for item in board["in_progress"]] == ["进行中事项"]
    assert [item["title"] for item in board["later"]] == ["以后事项"]
    assert [item["title"] for item in board["done_today"]] == ["今天做完"]
    assert board["counts"]["drafts"] == 0
    assert board["counts"]["remaining"] == 3
    assert board["counts"]["unconfirmed_total"] == 3
    assert board["due_today"][0]["due_date"] == today.isoformat()
    assert board["needs_reminder"] is True
    assert board["snooze_until"] is None


def test_set_done_and_reopen(client) -> None:
    created = client.post("/api/tasks", json={"title": "写周报"}).json()
    finished = service.set_done(created["id"], True)
    assert finished["status"] == "done"
    assert finished["completed_at"] == date.today().isoformat()
    reopened = service.set_done(created["id"], False)
    assert reopened["status"] == "todo"
    assert reopened["completed_at"] is None


def test_set_done_missing_task(client) -> None:
    with pytest.raises(PetAccessError, match="任务不存在"):
        service.set_done(9999, True)


def test_quick_add_defaults_due_today(client) -> None:
    created = service.quick_add("  买牛奶  ")
    assert created["title"] == "买牛奶"
    assert created["due_date"] == date.today().isoformat()
    assert created["due_time"] is None
    assert created["status"] == "todo"
    board = service.pet_snapshot()
    assert [item["title"] for item in board["due_today"]] == ["买牛奶"]


def test_quick_add_rejects_blank_title(client) -> None:
    with pytest.raises(PetAccessError, match="标题"):
        service.quick_add("   ")


def test_quick_add_keeps_long_and_multiline_text(client) -> None:
    long_line = "测" * 210
    created = service.quick_add(long_line)
    assert created["title"] == "测" * 200
    assert created["detail"] == long_line
    multi = service.quick_add("先写标题\n再写补充说明")
    assert multi["title"] == "先写标题"
    assert multi["detail"] == "先写标题\n再写补充说明"


def test_quick_add_reads_marks_and_creates_project(client) -> None:
    created = service.quick_add("交周报 ！高 #明天 @周会")
    assert created["title"] == "交周报"
    assert created["priority"] == "high"
    assert created["due_date"] == (date.today() + timedelta(days=1)).isoformat()
    assert created["project_name"] == "周会"
    again = service.quick_add("补纪要 @周会")
    assert again["project_id"] == created["project_id"]
    projects = client.get("/api/projects").json()
    assert [item["name"] for item in projects].count("周会") == 1


def test_quick_add_no_due_goes_to_in_progress(client) -> None:
    created = service.quick_add("整理桌面 #无")
    assert created["due_date"] is None
    board = service.pet_snapshot()
    assert [item["title"] for item in board["in_progress"]] == ["整理桌面"]


def test_quick_add_marks_only_first_line(client) -> None:
    created = service.quick_add("写方案 #无\n第二行 !高 保留")
    assert created["title"] == "写方案"
    assert created["detail"] == "写方案\n第二行 !高 保留"
    assert created["priority"] == "medium"


def test_quick_add_marks_without_title_create_no_project(client) -> None:
    with pytest.raises(PetAccessError, match="标题"):
        service.quick_add("!高 @空项目")
    assert client.get("/api/projects").json() == []


def test_logout_race_returns_logged_out(client) -> None:
    client.post("/api/tasks", json={"title": "还在库里"})
    logout_session()
    public = service.pet_public_snapshot()
    assert public["logged_in"] is False
    assert "今天" not in str(public)
    assert "还在库里" not in str(public)
    with pytest.raises(PetAccessError, match="请先登录"):
        service.set_done(1, True)
