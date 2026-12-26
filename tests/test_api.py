from __future__ import annotations

from datetime import date, timedelta


def test_missing_header_rejected(client):
    bare = client
    response = bare.get("/api/today", headers={"X-Today-Left": "0"})
    assert response.status_code == 403


def test_project_and_task_crud(client):
    created = client.post("/api/projects", json={"name": "网站改版", "summary": "首页重做"})
    assert created.status_code == 201
    project = created.json()
    assert project["name"] == "网站改版"
    assert project["open_count"] == 0

    listed = client.get("/api/projects")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    patched = client.patch(f"/api/projects/{project['id']}", json={"summary": "含导航"})
    assert patched.json()["summary"] == "含导航"

    task_resp = client.post(
        "/api/tasks",
        json={
            "title": "改导航",
            "detail": "移动端也要能用",
            "project_id": project["id"],
            "priority": "high",
            "due_date": date.today().isoformat(),
        },
    )
    assert task_resp.status_code == 201
    task = task_resp.json()
    assert task["project_name"] == "网站改版"
    assert task["status"] == "todo"
    assert task["created_at"]
    assert task["completed_at"] is None

    done = client.patch(f"/api/tasks/{task['id']}", json={"status": "done"})
    assert done.json()["status"] == "done"
    assert done.json()["completed_at"] == date.today().isoformat()

    undone = client.patch(f"/api/tasks/{task['id']}", json={"status": "todo"})
    assert undone.json()["status"] == "todo"
    assert undone.json()["completed_at"] is None

    deleted = client.delete(f"/api/tasks/{task['id']}")
    assert deleted.status_code == 200
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404

    restored = client.post("/api/tasks/restore", json=deleted.json())
    assert restored.status_code == 200
    assert restored.json()["title"] == "改导航"


def test_list_unassigned_tasks(client):
    project = client.post("/api/projects", json={"name": "有项目"}).json()
    assigned = client.post(
        "/api/tasks",
        json={"title": "项目任务", "project_id": project["id"]},
    ).json()
    loose = client.post("/api/tasks", json={"title": "无项目任务"}).json()

    listed = client.get("/api/tasks", params={"unassigned": "true"}).json()
    assert [item["id"] for item in listed] == [loose["id"]]
    assert listed[0]["project_id"] is None

    done = client.patch(f"/api/tasks/{loose['id']}", json={"status": "done"})
    assert done.status_code == 200
    after_done = client.get("/api/tasks?unassigned=true").json()
    assert [item["id"] for item in after_done] == [loose["id"]]
    assert after_done[0]["status"] == "done"

    deleted = client.delete(f"/api/projects/{project['id']}")
    assert deleted.status_code == 204
    after_delete = client.get("/api/tasks", params={"unassigned": True}).json()
    assert {item["id"] for item in after_delete} == {loose["id"], assigned["id"]}
    assert all(item["project_id"] is None for item in after_delete)


def test_delete_project_keeps_tasks(client):
    project = client.post("/api/projects", json={"name": "临时项目"}).json()
    task = client.post("/api/tasks", json={"title": "留下", "project_id": project["id"]}).json()
    deleted = client.delete(f"/api/projects/{project['id']}")
    assert deleted.status_code == 204
    kept = client.get(f"/api/tasks/{task['id']}").json()
    assert kept["project_id"] is None
    assert kept["title"] == "留下"


def test_today_groups(client):
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()

    client.post("/api/tasks", json={"title": "逾期事项", "due_date": yesterday, "priority": "low"})
    client.post("/api/tasks", json={"title": "今日事项", "due_date": today.isoformat(), "priority": "high"})
    client.post("/api/tasks", json={"title": "进行中事项"})
    client.post("/api/tasks", json={"title": "以后事项", "due_date": tomorrow})
    done = client.post("/api/tasks", json={"title": "今天做完", "due_date": today.isoformat()}).json()
    client.patch(f"/api/tasks/{done['id']}", json={"status": "done"})

    board = client.get("/api/today").json()
    assert board["today"] == today.isoformat()
    assert board["remaining"] == 3
    assert [item["title"] for item in board["overdue"]] == ["逾期事项"]
    assert [item["title"] for item in board["due_today"]] == ["今日事项"]
    assert [item["title"] for item in board["in_progress"]] == ["进行中事项"]
    assert [item["title"] for item in board["later"]] == ["以后事项"]
    assert [item["title"] for item in board["done_today"]] == ["今天做完"]
    assert board["done_today_count"] == 1


def test_reject_unknown_project(client):
    response = client.post("/api/tasks", json={"title": "无主", "project_id": 999})
    assert response.status_code == 400


def test_empty_title_rejected(client):
    response = client.post("/api/tasks", json={"title": "   "})
    assert response.status_code == 422


def test_create_task_with_due_time(client):
    today = date.today().isoformat()
    created = client.post(
        "/api/tasks",
        json={"title": "交稿", "due_date": today, "due_time": "18:30"},
    )
    assert created.status_code == 201
    task = created.json()
    assert task["due_date"] == today
    assert task["due_time"] == "18:30"

    cleared_time = client.patch(
        f"/api/tasks/{task['id']}",
        json={"clear_due_time": True},
    )
    assert cleared_time.status_code == 200
    assert cleared_time.json()["due_date"] == today
    assert cleared_time.json()["due_time"] is None

    cleared_date = client.patch(
        f"/api/tasks/{task['id']}",
        json={"due_time": "09:00", "due_date": today},
    )
    assert cleared_date.json()["due_time"] == "09:00"
    wiped = client.patch(f"/api/tasks/{task['id']}", json={"clear_due_date": True})
    assert wiped.json()["due_date"] is None
    assert wiped.json()["due_time"] is None


def test_due_time_requires_due_date(client):
    response = client.post("/api/tasks", json={"title": "没日期", "due_time": "10:00"})
    assert response.status_code == 422


def test_restore_keeps_due_time(client):
    today = date.today().isoformat()
    created = client.post(
        "/api/tasks",
        json={"title": "可撤销", "due_date": today, "due_time": "08:15"},
    ).json()
    deleted = client.delete(f"/api/tasks/{created['id']}")
    restored = client.post("/api/tasks/restore", json=deleted.json())
    assert restored.status_code == 200
    assert restored.json()["due_time"] == "08:15"
