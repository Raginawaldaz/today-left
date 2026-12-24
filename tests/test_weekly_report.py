from __future__ import annotations

from datetime import date

from app.db import connect, list_llm_logs
from app.logging_setup import setup_logging
from app.paths import log_path
from app.services import llm
from tests.conftest import TEST_PASSWORD, TEST_USERNAME

SECRET_TITLE = "周报任务正文标记XYZ"
SECRET_DETAIL = "周报备注标记XYZ"
SECRET_PROMPT = "自定义提示词标记XYZ"
SECRET_REPORT = "生成周报正文标记XYZ"
SECRET_URL = "https://weekly-llm.example.test/v1"
SECRET_KEY = "sk-weekly-secret-key-xyz"
INCOMPLETE_TITLE = "未完成参考事项XYZ"


def _complete(client, title: str, **extra) -> dict:
    payload = {"title": title, **extra}
    created = client.post("/api/tasks", json=payload)
    assert created.status_code == 201
    task = created.json()
    done = client.patch(f"/api/tasks/{task['id']}", json={"status": "done"})
    assert done.status_code == 200
    return done.json()


def _set_completed_at(task_id: int, value: str | None) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET completed_at = ? WHERE id = ?",
            (value, task_id),
        )


def _configure_llm(client) -> None:
    saved = client.put(
        "/api/settings",
        json={
            "llm_base_url": SECRET_URL,
            "llm_api_key": SECRET_KEY,
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )
    assert saved.status_code == 200


class _FakeMessage:
    def __init__(self, content: str) -> None:
        self.content = content


class _FakeChoice:
    def __init__(self, content: str) -> None:
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content: str) -> None:
        self.choices = [_FakeChoice(content)]


def _patch_llm(monkeypatch, captured: dict, content: str = SECRET_REPORT, error: Exception | None = None):
    class FakeCompletions:
        def create(self, **kwargs):
            captured["messages"] = kwargs.get("messages")
            if error is not None:
                raise error
            return _FakeResponse(content)

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(
        llm,
        "_client",
        lambda: (
            FakeClient(),
            {
                "llm_base_url": SECRET_URL,
                "llm_api_key": SECRET_KEY,
                "llm_model": "demo-model",
                "llm_supports_vision": False,
            },
        ),
    )


def test_weekly_report_requires_login(raw_client):
    assert raw_client.get("/api/weekly-report/dates").status_code == 401
    assert raw_client.post("/api/weekly-report/tasks", json={"dates": []}).status_code == 401
    assert raw_client.put(
        "/api/weekly-report/prompt",
        json={"weekly_report_prompt": "x"},
    ).status_code == 401
    assert raw_client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [1], "mode": "plain"},
    ).status_code == 401


def test_complete_records_local_date_and_recomplete(client, monkeypatch):
    created = client.post("/api/tasks", json={"title": "日期落档"}).json()
    monkeypatch.setattr("app.db.local_today", lambda: date(2026, 12, 20))
    first = client.patch(f"/api/tasks/{created['id']}", json={"status": "done"}).json()
    assert first["completed_at"] == "2026-12-20"

    undone = client.patch(f"/api/tasks/{created['id']}", json={"status": "todo"}).json()
    assert undone["completed_at"] is None

    monkeypatch.setattr("app.db.local_today", lambda: date(2026, 12, 24))
    again = client.patch(f"/api/tasks/{created['id']}", json={"status": "done"}).json()
    assert again["completed_at"] == "2026-12-24"


def test_discrete_dates_and_deleted_project(client):
    project = client.post("/api/projects", json={"name": "将删除的项目"}).json()
    first = _complete(client, "周一完成", project_id=project["id"], detail="备注一")
    second = _complete(client, "周三完成")
    third = _complete(client, "周五完成", project_id=project["id"])
    _set_completed_at(first["id"], "2026-12-21")
    _set_completed_at(second["id"], "2026-12-23")
    _set_completed_at(third["id"], "2026-12-25")
    deleted = client.delete(f"/api/projects/{project['id']}")
    assert deleted.status_code == 204

    dates = client.get("/api/weekly-report/dates").json()["dates"]
    assert [item["date"] for item in dates] == ["2026-12-25", "2026-12-23", "2026-12-21"]
    assert {item["date"]: item["count"] for item in dates} == {
        "2026-12-21": 1,
        "2026-12-23": 1,
        "2026-12-25": 1,
    }

    selected = client.post(
        "/api/weekly-report/tasks",
        json={"dates": ["2026-12-25", "2026-12-21"]},
    )
    assert selected.status_code == 200
    titles = [item["title"] for item in selected.json()["tasks"]]
    assert titles == ["周五完成", "周一完成"]
    assert all(item["project_name"] == "无项目" for item in selected.json()["tasks"])
    assert selected.json()["incomplete_tasks"] == []


def test_legacy_completed_at_migrates_on_reopen(client):
    stamped = _complete(client, "旧时间戳任务")
    empty = _complete(client, "空完成日任务")
    _set_completed_at(stamped["id"], "2026-12-18T15:30:00")
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET status = 'done', completed_at = NULL WHERE id = ?",
            (empty["id"],),
        )
        created_at = conn.execute(
            "SELECT created_at FROM tasks WHERE id = ?",
            (empty["id"],),
        ).fetchone()["created_at"]
    client.post("/api/auth/logout")
    login = client.post(
        "/api/auth/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    assert login.status_code == 200

    stamped_task = client.get(f"/api/tasks/{stamped['id']}").json()
    empty_task = client.get(f"/api/tasks/{empty['id']}").json()
    assert stamped_task["completed_at"] == "2026-12-18"
    assert empty_task["completed_at"] == str(created_at)[:10]

    found = client.post(
        "/api/weekly-report/tasks",
        json={"dates": ["2026-12-18", str(created_at)[:10]]},
    ).json()["tasks"]
    titles = {item["title"] for item in found}
    assert titles == {"旧时间戳任务", "空完成日任务"}


def test_weekly_report_prompt_persists_across_reopen(client):
    empty = client.get("/api/weekly-report/dates").json()
    assert empty["weekly_report_prompt"] == ""

    saved = client.put(
        "/api/weekly-report/prompt",
        json={"weekly_report_prompt": SECRET_PROMPT},
    )
    assert saved.status_code == 200
    assert saved.json()["weekly_report_prompt"] == SECRET_PROMPT
    assert client.get("/api/weekly-report/dates").json()["weekly_report_prompt"] == SECRET_PROMPT

    client.post("/api/auth/logout")
    login = client.post(
        "/api/auth/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    again = client.get("/api/weekly-report/dates").json()
    assert again["weekly_report_prompt"] == SECRET_PROMPT


def test_plain_generate_without_llm_and_ignores_invalid_ids(client):
    kept = _complete(client, SECRET_TITLE, detail=SECRET_DETAIL, priority="high")
    client.post("/api/tasks", json={"title": INCOMPLETE_TITLE})

    ignored = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [kept["id"], 99999],
            "include_incomplete": True,
            "prompt": "",
            "mode": "plain",
        },
    )
    assert ignored.status_code == 200
    text = ignored.json()["text"]
    assert SECRET_TITLE in text
    assert SECRET_DETAIL in text
    assert INCOMPLETE_TITLE in text
    assert "无项目" in text

    rejected = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [99999, 88888], "mode": "plain"},
    )
    assert rejected.status_code == 400

    ai_missing = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [kept["id"]], "mode": "ai"},
    )
    assert ai_missing.status_code == 400
    assert "设置" in ai_missing.json()["detail"]


def test_generate_rejects_foreign_task_ids(raw_client):
    alice = raw_client.post(
        "/api/auth/register",
        json={
            "username": "alice-weekly",
            "password": TEST_PASSWORD,
            "password_confirm": TEST_PASSWORD,
        },
    )
    assert alice.status_code == 200
    alice_task = _complete(raw_client, "只属于 Alice 的完成项")
    raw_client.post("/api/auth/logout")

    bob = raw_client.post(
        "/api/auth/register",
        json={
            "username": "bob-weekly",
            "password": TEST_PASSWORD,
            "password_confirm": TEST_PASSWORD,
        },
    )
    assert bob.status_code == 200
    stolen = raw_client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [alice_task["id"]], "mode": "plain"},
    )
    assert stolen.status_code == 400
    listed = raw_client.post(
        "/api/weekly-report/tasks",
        json={"dates": [date.today().isoformat()]},
    )
    assert listed.json()["tasks"] == []


def test_ai_generate_uses_custom_or_default_prompt(client, monkeypatch):
    task = _complete(client, SECRET_TITLE, detail=SECRET_DETAIL)
    _configure_llm(client)
    captured: dict = {}
    _patch_llm(monkeypatch, captured)

    custom = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [task["id"]],
            "prompt": SECRET_PROMPT,
            "mode": "ai",
        },
    )
    assert custom.status_code == 200
    assert custom.json()["text"] == SECRET_REPORT
    assert captured["messages"][0]["content"] == SECRET_PROMPT
    assert SECRET_TITLE in captured["messages"][1]["content"]
    assert client.get("/api/weekly-report/dates").json()["weekly_report_prompt"] == SECRET_PROMPT

    logs = list_llm_logs()
    assert logs
    assert logs[0]["status"] == "ok"
    assert logs[0]["model"] == "demo-model"

    captured.clear()
    fallback = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [task["id"]], "prompt": "", "mode": "ai"},
    )
    assert fallback.status_code == 200
    assert captured["messages"][0]["content"] == llm.DEFAULT_WEEKLY_REPORT_PROMPT
    assert client.get("/api/weekly-report/dates").json()["weekly_report_prompt"] == ""


def test_weekly_outer_log_hides_sensitive_content(client, monkeypatch):
    setup_logging(debug=False)
    task = _complete(client, SECRET_TITLE, detail=SECRET_DETAIL)
    _configure_llm(client)
    captured: dict = {}
    _patch_llm(
        monkeypatch,
        captured,
        error=RuntimeError(
            f"failed {SECRET_URL} {SECRET_KEY} {SECRET_TITLE} {SECRET_PROMPT} {SECRET_REPORT}"
        ),
    )
    failed = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [task["id"]],
            "prompt": SECRET_PROMPT,
            "mode": "ai",
        },
    )
    assert failed.status_code == 400
    assert SECRET_TITLE not in failed.text
    assert SECRET_PROMPT not in failed.text
    assert SECRET_URL not in failed.text
    assert SECRET_KEY not in failed.text

    text = log_path().read_text(encoding="utf-8") if log_path().exists() else ""
    assert "llm_request_failed" in text
    assert SECRET_TITLE not in text
    assert SECRET_DETAIL not in text
    assert SECRET_PROMPT not in text
    assert SECRET_REPORT not in text
    assert SECRET_URL not in text
    assert "weekly-llm.example.test" not in text
    assert SECRET_KEY not in text
