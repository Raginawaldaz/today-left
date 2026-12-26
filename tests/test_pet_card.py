"""桌宠卡片进程内接口。"""

from __future__ import annotations

import time
from datetime import date

from app.agent.job import (
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    job_snapshot,
    reset_job_runner_for_tests,
)
from app.agent.registry import set_harnesses_for_tests
from app.pet.card import PetCardApi
from tests.fakes import FakeHarness


def _api() -> tuple[PetCardApi, dict[str, int]]:
    calls = {"open": 0, "close": 0, "changed": 0}
    api = PetCardApi(
        on_open_main=lambda: calls.__setitem__("open", calls["open"] + 1),
        on_close=lambda: calls.__setitem__("close", calls["close"] + 1),
        on_changed=lambda: calls.__setitem__("changed", calls["changed"] + 1),
    )
    return api, calls


def test_card_snapshot_hides_tasks_when_logged_out(raw_client) -> None:
    api, _calls = _api()
    snapshot = api.snapshot()
    assert snapshot["logged_in"] is False
    assert "overdue" not in snapshot


def test_card_quick_add_and_toggle(client) -> None:
    api, calls = _api()
    created = api.quick_add("卡片新增")
    assert created["ok"] is True
    assert created["task"]["due_date"] == date.today().isoformat()
    task_id = created["task"]["id"]
    done = api.set_done(task_id, True)
    assert done["ok"] is True
    assert done["task"]["status"] == "done"
    board = api.snapshot()
    assert board["logged_in"] is True
    assert board["drafts"] == []
    assert [item["title"] for item in board["done_today"]] == ["卡片新增"]
    assert calls["changed"] == 2


def test_card_open_and_close_callbacks(client) -> None:
    api, calls = _api()
    assert api.open_main() == {"ok": True}
    assert api.close_card() == {"ok": True}
    assert calls["open"] == 1
    assert calls["close"] == 1


def test_card_profile_skips_image_when_revision_matches(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    from app.pet.profile import revision, save_image, save_name
    from tests.test_pet_profile import png_bytes

    api, _calls = _api()
    current = revision()
    assert api.profile(current) == {"revision": current}
    save_name("团子")
    save_image("idle", png_bytes())
    payload = api.profile(current)
    assert payload["name"] == "团子"
    assert str(payload["avatar"]).startswith("data:image/png;base64,")
    assert api.profile(payload["revision"]) == {"revision": payload["revision"]}


def _wait_job(timeout: float = 2.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = job_snapshot()
        if snap["status"] != STATUS_RUNNING:
            return snap
        time.sleep(0.02)
    raise AssertionError("任务未在时限内结束")


def test_card_select_agent_is_remembered(client, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness(harness_id="fake"), FakeHarness(harness_id="other")])
    api, _calls = _api()
    saved = api.select_agent("other")
    assert saved["ok"] is True
    status = api.agent_status()
    assert status["selected_harness_id"] == "other"
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_dispatch_requires_login(raw_client) -> None:
    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness()])
    api, _calls = _api()
    denied = api.dispatch_prompt("整理一下", "C:/tmp", "fake")
    assert denied["ok"] is False
    assert denied["logged_in"] is False
    status = api.agent_status()
    assert status["logged_in"] is False
    assert status["task_jobs"] == {}
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_dispatch_prompt_needs_workdir(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    fake = FakeHarness()
    set_harnesses_for_tests([fake])
    api, _calls = _api()
    missing = api.dispatch_prompt("整理目录", "", "fake")
    assert missing["ok"] is False
    assert missing["need_workdir"] is True
    assert api.snapshot()["due_today"] == []
    started = api.dispatch_prompt("整理目录", str(tmp_path), "fake")
    assert started["ok"] is True
    snap = _wait_job()
    assert snap["status"] == STATUS_SUCCEEDED
    assert fake.runs
    done = api.snapshot()["done_today"]
    assert [item["title"] for item in done] == ["整理目录"]
    assert snap["task_id"] == done[0]["id"]
    assert done[0]["due_date"] == date.today().isoformat()
    status = api.agent_status()
    assert status["task_jobs"][str(done[0]["id"])]["result"]
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_prompt_is_recorded_while_running(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    fake = FakeHarness(block=True)
    set_harnesses_for_tests([fake])
    api, _calls = _api()
    started = api.dispatch_prompt("整理目录", str(tmp_path), "fake")
    assert started["ok"] is True
    assert fake.started.wait(timeout=2)
    board = api.snapshot()
    due = board["due_today"]
    assert [item["title"] for item in due] == ["整理目录"]
    assert due[0]["status"] == "todo"
    assert due[0]["due_date"] == date.today().isoformat()
    assert board["done_today"] == []
    status = api.agent_status()
    assert status["job"]["task_id"] == due[0]["id"]
    fake.release.set()
    snap = _wait_job()
    assert snap["status"] == STATUS_SUCCEEDED
    done = api.snapshot()["done_today"]
    assert [item["id"] for item in done] == [due[0]["id"]]
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_prompt_splits_long_text_into_title_and_detail(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness()])
    api, _calls = _api()
    text = "第一行标题\n第二行说明"
    assert api.dispatch_prompt(text, str(tmp_path), "fake")["ok"] is True
    _wait_job()
    done = api.snapshot()["done_today"]
    assert done[0]["title"] == "第一行标题"
    assert done[0]["detail"] == text
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_prompt_failure_keeps_open_task(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness(error="执行失败")])
    api, _calls = _api()
    assert api.dispatch_prompt("会失败的事", str(tmp_path), "fake")["ok"] is True
    snap = _wait_job()
    assert snap["status"] == STATUS_FAILED
    board = api.snapshot()
    due = board["due_today"]
    assert [item["title"] for item in due] == ["会失败的事"]
    assert due[0]["status"] == "todo"
    assert snap["task_id"] == due[0]["id"]
    assert board["done_today"] == []
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_prompt_busy_does_not_keep_unsent_task(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    fake = FakeHarness(block=True)
    set_harnesses_for_tests([fake])
    api, _calls = _api()
    assert api.dispatch_prompt("第一件", str(tmp_path), "fake")["ok"] is True
    assert fake.started.wait(timeout=2)
    busy = api.dispatch_prompt("第二件", str(tmp_path), "fake")
    assert busy["ok"] is False
    assert busy.get("busy") is True
    titles = [item["title"] for item in api.snapshot()["due_today"]]
    assert titles == ["第一件"]
    fake.release.set()
    _wait_job()
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_dispatch_task_uses_project_repo(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    fake = FakeHarness()
    set_harnesses_for_tests([fake])
    from app.core import db

    project = client.post("/api/projects", json={"name": "仓库项目"}).json()
    db.update_project(project["id"], {"git_repo_path": str(tmp_path)})
    created = client.post(
        "/api/tasks",
        json={"title": "修首页", "project_id": project["id"]},
    )
    assert created.status_code == 201
    task_id = created.json()["id"]
    api, _calls = _api()
    prepared = api.prepare_task(task_id)
    assert prepared["ok"] is True
    assert prepared["need_workdir"] is False
    started = api.dispatch_task(task_id, "fake")
    assert started["ok"] is True
    snap = _wait_job()
    assert snap["status"] == STATUS_SUCCEEDED
    assert snap["task_id"] == task_id
    prompt, cwd = fake.runs[0]
    assert "修首页" in prompt
    assert cwd == str(tmp_path.resolve())
    status = api.agent_status()
    assert status["task_jobs"][str(task_id)]["result"]
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_keeps_previous_task_job_after_next_dispatch(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    fake = FakeHarness(result="第一件完成")
    set_harnesses_for_tests([fake])
    from app.core import db

    project = client.post("/api/projects", json={"name": "仓库项目"}).json()
    db.update_project(project["id"], {"git_repo_path": str(tmp_path)})
    first = client.post(
        "/api/tasks",
        json={"title": "任务A", "project_id": project["id"]},
    ).json()
    second = client.post(
        "/api/tasks",
        json={"title": "任务B", "project_id": project["id"]},
    ).json()
    api, _calls = _api()
    assert api.dispatch_task(first["id"], "fake")["ok"] is True
    _wait_job()
    fake.result = "第二件完成"
    assert api.dispatch_task(second["id"], "fake")["ok"] is True
    _wait_job()
    status = api.agent_status()
    assert status["task_jobs"][str(first["id"])]["result"] == "第一件完成"
    assert status["task_jobs"][str(second["id"])]["result"] == "第二件完成"
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_dispatch_task_without_repo_asks_for_folder(client) -> None:
    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness()])
    created = client.post("/api/tasks", json={"title": "无仓库任务"})
    task_id = created.json()["id"]
    api, _calls = _api()
    prepared = api.prepare_task(task_id)
    assert prepared["need_workdir"] is True
    missing = api.dispatch_task(task_id, "fake")
    assert missing["need_workdir"] is True
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def _task_with_repo(client, tmp_path, title: str, detail: str = "") -> int:
    """创建带本地仓库路径的任务，返回任务 id。"""
    from app.core import db

    project = client.post("/api/projects", json={"name": "仓库项目"}).json()
    db.update_project(project["id"], {"git_repo_path": str(tmp_path)})
    payload = {"title": title, "project_id": project["id"]}
    if detail:
        payload["detail"] = detail
    created = client.post("/api/tasks", json=payload)
    assert created.status_code == 201
    return int(created.json()["id"])


def test_card_task_prompt_includes_detail(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    fake = FakeHarness()
    set_harnesses_for_tests([fake])
    note = "准备把inkbot的知识库更新然后准备上线"
    task_id = _task_with_repo(client, tmp_path, "inkbot上线", note)
    api, _calls = _api()
    prepared = api.prepare_task(task_id)
    assert prepared["ok"] is True
    assert "任务：inkbot上线" in prepared["prompt"]
    assert f"备注：{note}" in prepared["prompt"]
    assert "请在当前工作目录完成这件事" not in prepared["prompt"]
    started = api.dispatch_task(task_id, "fake")
    assert started["ok"] is True
    _wait_job()
    prompt, _cwd = fake.runs[0]
    assert "任务：inkbot上线" in prompt
    assert f"备注：{note}" in prompt
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_dispatch_task_uses_edited_prompt(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    fake = FakeHarness()
    set_harnesses_for_tests([fake])
    task_id = _task_with_repo(client, tmp_path, "原始标题", "原始备注")
    api, _calls = _api()
    started = api.dispatch_task(task_id, "fake", str(tmp_path), "改过的提示词")
    assert started["ok"] is True
    snap = _wait_job()
    assert snap["task_id"] == task_id
    prompt, _cwd = fake.runs[0]
    assert "改过的提示词" in prompt
    assert "原始标题" not in prompt
    assert "原始备注" not in prompt
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_card_dispatch_task_rejects_blank_or_long_prompt(client, tmp_path) -> None:
    reset_job_runner_for_tests()
    set_harnesses_for_tests([FakeHarness()])
    task_id = _task_with_repo(client, tmp_path, "校验任务")
    api, _calls = _api()
    blank = api.dispatch_task(task_id, "fake", str(tmp_path), "   ")
    assert blank["ok"] is False
    assert blank["detail"] == "请输入要交给 Agent 的内容"
    too_long = api.dispatch_task(task_id, "fake", str(tmp_path), "x" * 4001)
    assert too_long["ok"] is False
    assert too_long["detail"] == "内容过长"
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)
