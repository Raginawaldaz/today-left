"""本机 Agent 文本生成：临时目录、材料与截图文件、取消、超时与设置分流。"""

from __future__ import annotations

import base64
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent import textgen
from app.agent.harness import AgentHarness, HarnessError, HarnessInfo
from app.agent.registry import set_harnesses_for_tests
from app.core.db import connect, init_schema, list_llm_logs
from app.services import llm

PNG_BYTES = b"\x89PNG\r\n\x1a\nfake"
PNG_B64 = base64.b64encode(PNG_BYTES).decode("ascii")
DRAFT_JSON = (
    '{"projects":[{"name":"网站改版","summary":"","tasks":'
    '[{"title":"改导航","detail":"","priority":"high","due_date":null}]}]}'
)


@pytest.fixture
def agent(monkeypatch):
    """注册一个假 Agent：记录每次运行时临时目录里的文件，并可阻塞或失败。"""
    state = SimpleNamespace(
        available=True,
        result="AGENT-OK",
        mode="ok",
        calls=[],
        created=0,
        started=threading.Event(),
    )

    class Fake(AgentHarness):
        harness_id = "fake"
        display_name = "假 Agent"

        def __init__(self) -> None:
            state.created += 1
            self.release = threading.Event()

        def detect(self) -> HarnessInfo:
            return HarnessInfo("fake", "假 Agent", state.available, "未检测到假 Agent", "安装假 Agent")

        def run(self, prompt, cwd, on_progress, timeout_s, options=None):
            files = {item.name: item.read_bytes() for item in Path(cwd).iterdir()}
            state.calls.append({"prompt": prompt, "cwd": cwd, "files": files, "options": options})
            state.started.set()
            if state.mode == "block":
                self.release.wait(timeout=15)
            if state.mode == "fail":
                raise HarnessError("调用失败：boom")
            return state.result

        def cancel(self) -> None:
            self.release.set()

    other = SimpleNamespace(
        harness_id="other", display_name="另一个", detect=lambda: HarnessInfo("other", "另一个", False, "未检测到另一个", "装它")
    )
    shared = Fake()
    state.created = 0
    monkeypatch.setattr(textgen, "get_harness", lambda wanted: {"fake": shared, "other": other}.get(wanted))
    monkeypatch.setattr(textgen, "list_harnesses", lambda: [shared.detect(), other.detect()])
    return state


def test_run_writes_material_and_images_then_removes_workdir(agent):
    text = textgen.run_text_agent(
        "fake", "【任务】\n整理\n\n【材料】\n改导航", [("image/png", PNG_B64)], "opus", "high"
    )
    assert text == "AGENT-OK"
    call = agent.calls[0]
    assert call["files"]["input.md"].decode("utf-8").startswith("【任务】")
    assert "shot-1.png" in call["files"]["input.md"].decode("utf-8")
    assert call["files"]["shot-1.png"] == PNG_BYTES
    assert "input.md" in call["prompt"] and "shot-1.png" in call["prompt"]
    assert call["options"].model == "opus" and call["options"].effort == "high"
    assert not Path(call["cwd"]).exists()


def test_each_run_uses_a_fresh_harness_instance(agent):
    textgen.run_text_agent("fake", "一")
    textgen.run_text_agent("fake", "二")
    assert agent.created == 2


def test_unsafe_model_value_is_dropped(agent):
    textgen.run_text_agent("fake", "x", None, "--dangerously-skip-permissions", "high")
    assert agent.calls[0]["options"].model == ""


def test_failure_becomes_text_agent_error_and_cleans_up(agent):
    agent.mode = "fail"
    with pytest.raises(textgen.TextAgentError) as caught:
        textgen.run_text_agent("fake", "hi")
    assert "调用失败" in caught.value.detail
    assert not Path(agent.calls[0]["cwd"]).exists()


def test_unknown_and_unavailable_agents_are_rejected(agent):
    with pytest.raises(textgen.TextAgentError):
        textgen.run_text_agent("nope", "hi")
    agent.available = False
    with pytest.raises(textgen.TextAgentError) as caught:
        textgen.run_text_agent("fake", "hi")
    assert "未检测到" in caught.value.detail


def test_cancel_stops_run_and_cleans_workdir(agent):
    agent.mode = "block"
    outcome: dict = {}

    def worker() -> None:
        try:
            textgen.run_text_agent("fake", "hi")
        except textgen.TextAgentError as exc:
            outcome["detail"] = exc.detail

    thread = threading.Thread(target=worker)
    thread.start()
    assert agent.started.wait(timeout=10)
    assert textgen.cancel_text_jobs() == 1
    thread.join(timeout=15)
    assert not thread.is_alive()
    assert outcome["detail"] == textgen.CANCELLED_DETAIL
    assert not Path(agent.calls[0]["cwd"]).exists()


def test_timeout_stops_run(agent, monkeypatch):
    agent.mode = "block"
    monkeypatch.setattr(textgen, "JOB_TIMEOUT_S", 1)
    with pytest.raises(textgen.TextAgentError) as caught:
        textgen.run_text_agent("fake", "hi")
    assert caught.value.detail == textgen.TIMEOUT_DETAIL


def test_new_harness_is_not_the_registered_instance():
    from tests.fakes import FakeHarness

    registered = FakeHarness()
    set_harnesses_for_tests([registered])
    try:
        fresh = textgen._new_harness("fake")
    finally:
        set_harnesses_for_tests(None)
    assert fresh is not None and fresh is not registered
    assert textgen._new_harness("") is None


def test_cleanup_removes_only_stale_workdirs(monkeypatch, tmp_path):
    monkeypatch.setattr(textgen.tempfile, "gettempdir", lambda: str(tmp_path))
    old = tmp_path / f"{textgen.TEMP_PREFIX}old"
    fresh = tmp_path / f"{textgen.TEMP_PREFIX}fresh"
    other = tmp_path / "unrelated"
    for folder in (old, fresh, other):
        folder.mkdir()
    stale_time = time.time() - textgen.STALE_WORKDIR_S - 60
    os.utime(old, (stale_time, stale_time))
    assert textgen.cleanup_stale_workdirs() == 1
    assert not old.exists()
    assert fresh.exists() and other.exists()


def test_settings_default_to_api(client):
    body = client.get("/api/settings").json()
    assert body["ai_source"] == "api"
    assert body["ai_ready"] is False
    assert body["ai_label"] == "API 密钥"


def test_agent_source_saved_and_not_reset_by_other_saves(client, agent):
    saved = client.put(
        "/api/settings",
        json={
            "llm_base_url": "",
            "llm_model": "",
            "ai_source": "agent",
            "ai_agent_id": "fake",
            "ai_agent_model": "opus",
            "ai_agent_effort": "high",
        },
    )
    assert saved.status_code == 200
    data = saved.json()
    assert data["ai_source"] == "agent"
    assert data["ai_ready"] is True
    assert data["ai_label"] == "假 Agent"
    assert data["ai_supports_vision"] is True
    assert data["ai_agent_model"] == "opus"
    # 只改 Git 作者的保存不带 ai 字段，不能把生成方式改回去
    again = client.put(
        "/api/settings",
        json={"llm_base_url": "", "llm_model": "", "git_author_names": "me"},
    ).json()
    assert again["ai_source"] == "agent"
    assert again["ai_agent_id"] == "fake"
    # 换 Agent 时，没带模型就清空旧模型
    client.put("/api/settings", json={"llm_base_url": "", "llm_model": "", "ai_agent_id": "other"})
    assert client.get("/api/settings").json()["ai_agent_model"] == ""


def test_agent_source_rejects_unknown_agent_and_missing_choice(client, agent):
    base = {"llm_base_url": "", "llm_model": ""}
    unknown = client.put("/api/settings", json={**base, "ai_source": "agent", "ai_agent_id": "nope"})
    assert unknown.status_code == 400
    missing = client.put("/api/settings", json={**base, "ai_source": "agent"})
    assert missing.status_code == 400
    assert client.get("/api/settings").json()["ai_source"] == "api"


def test_uninstalled_agent_can_be_saved_but_is_not_ready(client, agent):
    agent.available = False
    saved = client.put(
        "/api/settings",
        json={"llm_base_url": "", "llm_model": "", "ai_source": "agent", "ai_agent_id": "fake"},
    ).json()
    assert saved["ai_ready"] is False
    assert saved["ai_supports_vision"] is False
    assert "未检测到" in saved["ai_note"]


def test_switching_source_keeps_api_key(client, agent):
    client.put(
        "/api/settings",
        json={"llm_base_url": "https://example.test/v1", "llm_api_key": "secret-key", "llm_model": "demo"},
    )
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_model": "demo",
            "ai_source": "agent",
            "ai_agent_id": "fake",
        },
    )
    back = client.put(
        "/api/settings",
        json={"llm_base_url": "https://example.test/v1", "llm_model": "demo", "ai_source": "api"},
    ).json()
    assert back["llm_key_set"] is True
    assert back["ai_ready"] is True
    assert back["ai_label"] == "API 密钥"


def test_agents_endpoint_lists_installed_and_missing(client, agent):
    body = client.get("/api/ai/agents").json()
    items = {item["id"]: item for item in body["agents"]}
    assert items["fake"]["usable"] is True
    assert items["other"]["usable"] is False
    assert items["other"]["note"] == "未检测到另一个"
    assert body["default_agent_id"] == "fake"
    options = client.get("/api/ai/agent-options", params={"harness_id": "fake"}).json()
    assert options == {"models": [], "efforts": []}
    assert client.post("/api/ai/cancel").json() == {"cancelled": 0}


def _use_agent(client) -> None:
    saved = client.put(
        "/api/settings",
        json={"llm_base_url": "", "llm_model": "", "ai_source": "agent", "ai_agent_id": "fake"},
    )
    assert saved.status_code == 200


def test_extract_goes_through_agent_with_image(client, agent, monkeypatch):
    _use_agent(client)
    captured: dict = {}

    def fake_run(agent_id, document, images, model, effort):
        captured.update(agent_id=agent_id, document=document, images=images)
        return DRAFT_JSON

    monkeypatch.setattr(llm, "run_text_agent", fake_run)
    response = client.post(
        "/api/extract",
        data={"text": "改导航"},
        files={"images": ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert response.status_code == 200
    assert response.json()["projects"][0]["name"] == "网站改版"
    assert captured["agent_id"] == "fake"
    assert "【材料】" in captured["document"] and "改导航" in captured["document"]
    assert captured["images"][0][0] == "image/png"
    assert list_llm_logs()[0]["base_url"] == "agent:fake"


def test_extract_agent_receives_documents_with_images(client, agent, monkeypatch):
    _use_agent(client)
    captured: dict = {}

    def fake_run(agent_id, document, images, model, effort):
        captured.update(document=document, images=images)
        return DRAFT_JSON

    monkeypatch.setattr(llm, "run_text_agent", fake_run)
    response = client.post(
        "/api/extract",
        data={"text": "改导航"},
        files=[
            ("images", ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")),
            ("documents", ("plan.txt", "文档里的补充任务".encode(), "text/plain")),
        ],
    )
    assert response.status_code == 200
    assert "改导航" in captured["document"] and "文档里的补充任务" in captured["document"]
    assert captured["images"][0][0] == "image/png"


def test_extract_reports_unavailable_agent(client, agent):
    _use_agent(client)
    agent.available = False
    response = client.post("/api/extract", json={"text": "明天改导航"})
    assert response.status_code == 400
    assert "未检测到" in response.json()["detail"]
    with_image = client.post(
        "/api/extract",
        data={"text": "看图"},
        files={"images": ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert with_image.status_code == 400
    assert "当前不可用" in with_image.json()["detail"]


def test_extract_agent_error_message_is_returned(client, agent, monkeypatch):
    _use_agent(client)

    def boom(*_args, **_kwargs):
        raise textgen.TextAgentError("Claude Code 未登录")

    monkeypatch.setattr(llm, "run_text_agent", boom)
    response = client.post("/api/extract", json={"text": "明天改导航"})
    assert response.status_code == 400
    assert "Claude Code 未登录" in response.json()["detail"]


def test_extract_end_to_end_uses_input_file(client, agent):
    _use_agent(client)
    agent.result = DRAFT_JSON
    response = client.post("/api/extract", json={"text": "明天改导航"})
    assert response.status_code == 200
    material = agent.calls[0]["files"]["input.md"].decode("utf-8")
    assert "明天改导航" in material and "工作清单助手" in material


def test_weekly_report_uses_agent(client, agent, monkeypatch):
    _use_agent(client)
    created = client.post("/api/tasks", json={"title": "写周报素材"}).json()
    client.patch(f"/api/tasks/{created['id']}", json={"status": "done"})
    captured: dict = {}

    def fake_run(agent_id, document, images, model, effort):
        captured["document"] = document
        return "周报由 Agent 生成"

    monkeypatch.setattr(llm, "run_text_agent", fake_run)
    response = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [created["id"]], "mode": "ai", "prompt": "按项目分组"},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "周报由 Agent 生成"
    assert "按项目分组" in captured["document"] and "写周报素材" in captured["document"]


def test_legacy_vault_without_ai_columns_migrates_to_api(client):
    with connect() as conn:
        for column in ("ai_source", "ai_agent_id", "ai_agent_model", "ai_agent_effort"):
            conn.execute(f"ALTER TABLE account_settings DROP COLUMN {column}")
        init_schema(conn)
    assert client.get("/api/settings").json()["ai_source"] == "api"
