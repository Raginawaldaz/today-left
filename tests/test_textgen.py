"""本机 Agent 只读文本生成：调用参数、截图临时文件、取消、超时与设置分流。"""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from app.agent import textgen
from app.agent.cli_harness import CliHarness
from app.agent.harness import HarnessInfo
from app.core.db import connect, list_llm_logs
from app.services import llm

PNG_B64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
DRAFT_JSON = (
    '{"projects":[{"name":"网站改版","summary":"","tasks":'
    '[{"title":"改导航","detail":"","priority":"high","due_date":null}]}]}'
)
SCRIPT = """
import json, os, sys, time
data = "" if sys.stdin is None else sys.stdin.read()
record = {"argv": sys.argv[1:], "stdin": data, "cwd": os.getcwd(), "files": sorted(os.listdir("."))}
with open(os.environ["FAKE_OUT"], "w", encoding="utf-8") as handle:
    json.dump(record, handle, ensure_ascii=False)
if os.environ.get("FAKE_MODE") == "sleep":
    time.sleep(30)
if os.environ.get("FAKE_MODE") == "fail":
    sys.stderr.write("boom")
    sys.exit(1)
print(os.environ["FAKE_STDOUT"])
"""

CLAUDE_STDOUT = json.dumps({"type": "result", "result": "CLAUDE-OK"})
CURSOR_STDOUT = json.dumps({"type": "result", "result": "CURSOR-OK"})
AGY_STDOUT = json.dumps({"event": "result", "result": {"response": "AGY-OK", "status": "SUCCESS"}})


class FakeCli(CliHarness):
    """用本机 Python 冒充 Agent CLI，记录收到的参数与标准输入。"""

    display_name = "假 Agent"
    missing_hint = "未检测到假 Agent"
    start_failed = "无法启动假 Agent"

    def __init__(self, harness_id: str, work: Path, stdout: str, mode: str = "ok") -> None:
        super().__init__()
        self.harness_id = harness_id
        self.out = work / f"{harness_id}.json"
        script = work / "fake_cli.py"
        script.write_text(SCRIPT, encoding="utf-8")
        self.script = script
        self.stdout = stdout
        self.mode = mode

    def resolve_launch(self) -> list[str] | None:
        return [sys.executable, str(self.script)]

    def build_args(self, prompt, options=None):
        return []

    def build_environment(self) -> dict[str, str]:
        return {
            **os.environ,
            "FAKE_OUT": str(self.out),
            "FAKE_STDOUT": self.stdout,
            "FAKE_MODE": self.mode,
        }

    def record(self) -> dict:
        return json.loads(self.out.read_text(encoding="utf-8"))


@pytest.fixture
def install(monkeypatch, tmp_path):
    def _install(harness_id: str, stdout: str, mode: str = "ok") -> FakeCli:
        fake = FakeCli(harness_id, tmp_path, stdout, mode)
        monkeypatch.setattr(textgen, "get_harness", lambda wanted: fake if wanted == harness_id else None)
        return fake

    return _install


def test_claude_runs_read_only_with_image_on_stdin(install):
    fake = install("claude", CLAUDE_STDOUT)
    text = textgen.run_text_agent("claude", "整理这些", [("image/png", PNG_B64)], "opus", "high")
    assert text == "CLAUDE-OK"
    record = fake.record()
    argv = record["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert "--safe-mode" in argv
    assert "--no-session-persistence" in argv
    assert argv[argv.index("--model") + 1] == "opus"
    assert argv[argv.index("--effort") + 1] == "high"
    message = json.loads(record["stdin"])
    parts = message["message"]["content"]
    assert parts[0]["text"] == "整理这些"
    assert parts[1]["source"]["data"] == PNG_B64
    assert not Path(record["cwd"]).exists()


def test_pi_writes_images_to_workdir_and_removes_them(install):
    fake = install("pi", "PI-OK")
    text = textgen.run_text_agent("pi", "整理这些", [("image/png", PNG_B64)])
    assert text == "PI-OK"
    record = fake.record()
    assert "--no-tools" in record["argv"]
    assert "--no-session" in record["argv"]
    assert "@shot-1.png" in record["argv"]
    assert record["files"] == ["shot-1.png"]
    assert record["stdin"].strip() == "整理这些"
    assert not Path(record["cwd"]).exists()


def test_cursor_uses_ask_mode_and_rejects_images(install):
    fake = install("cursor", CURSOR_STDOUT)
    assert textgen.run_text_agent("cursor", "只要文字") == "CURSOR-OK"
    argv = fake.record()["argv"]
    assert argv[argv.index("--mode") + 1] == "ask"
    assert argv[-1] == "只要文字"
    with pytest.raises(textgen.TextAgentError) as caught:
        textgen.run_text_agent("cursor", "带图", [("image/png", PNG_B64)])
    assert "图片" in caught.value.detail


def test_agy_prompt_is_attached_and_long_prompt_rejected(install):
    fake = install("agy", AGY_STDOUT)
    assert textgen.run_text_agent("agy", "你好") == "AGY-OK"
    argv = fake.record()["argv"]
    assert "-p=你好" in argv
    assert argv[argv.index("--mode") + 1] == "plan"
    assert "--sandbox" in argv
    with pytest.raises(textgen.TextAgentError) as caught:
        textgen.run_text_agent("agy", "长" * 20_001)
    assert "太长" in caught.value.detail


def test_unsupported_agent_is_rejected(install):
    install("codex", "x")
    with pytest.raises(textgen.TextAgentError):
        textgen.run_text_agent("codex", "hi")


def test_unsafe_model_value_is_dropped(install):
    fake = install("claude", CLAUDE_STDOUT)
    textgen.run_text_agent("claude", "x", None, "--dangerously-skip-permissions", "high")
    assert "--dangerously-skip-permissions" not in fake.record()["argv"]
    assert "--model" not in fake.record()["argv"]


def test_failure_becomes_text_agent_error(install):
    install("pi", "x", mode="fail")
    with pytest.raises(textgen.TextAgentError) as caught:
        textgen.run_text_agent("pi", "hi")
    assert "调用失败" in caught.value.detail


def test_cancel_stops_process_and_cleans_workdir(install):
    fake = install("pi", "x", mode="sleep")
    outcome: dict = {}

    def worker() -> None:
        try:
            textgen.run_text_agent("pi", "hi")
        except textgen.TextAgentError as exc:
            outcome["detail"] = exc.detail

    thread = threading.Thread(target=worker)
    thread.start()
    deadline = time.time() + 15
    while not fake.out.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert fake.out.exists()
    assert textgen.cancel_text_jobs() == 1
    thread.join(timeout=15)
    assert not thread.is_alive()
    assert outcome["detail"] == textgen.CANCELLED_DETAIL
    assert not Path(fake.record()["cwd"]).exists()


def test_timeout_stops_process(install, monkeypatch):
    install("pi", "x", mode="sleep")
    monkeypatch.setattr(textgen, "JOB_TIMEOUT_S", 1)
    with pytest.raises(textgen.TextAgentError) as caught:
        textgen.run_text_agent("pi", "hi")
    assert caught.value.detail == textgen.TIMEOUT_DETAIL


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


def _agent_infos(*items: tuple[str, str, bool]) -> list[HarnessInfo]:
    return [
        HarnessInfo(harness_id=item[0], display_name=item[1], available=item[2], note="note", install_hint="")
        for item in items
    ]


@pytest.fixture
def agents_present(monkeypatch, install):
    install("claude", CLAUDE_STDOUT)
    monkeypatch.setattr(
        textgen,
        "list_harnesses",
        lambda: _agent_infos(("claude", "Claude Code", True), ("codex", "Codex CLI", True), ("pi", "Pi", False)),
    )


def test_settings_default_to_api(client):
    body = client.get("/api/settings").json()
    assert body["ai_source"] == "api"
    assert body["ai_ready"] is False
    assert body["ai_label"] == "API 密钥"


def test_agent_source_saved_and_not_reset_by_other_saves(client, agents_present):
    saved = client.put(
        "/api/settings",
        json={
            "llm_base_url": "",
            "llm_model": "",
            "ai_source": "agent",
            "ai_agent_id": "claude",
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
    assert again["ai_agent_id"] == "claude"
    # 换 Agent 时，没带模型就清空旧模型
    client.put(
        "/api/settings",
        json={"llm_base_url": "", "llm_model": "", "ai_agent_id": "pi"},
    )
    assert client.get("/api/settings").json()["ai_agent_model"] == ""


def test_agent_source_rejects_unconfirmed_agent_and_missing_choice(client, agents_present):
    base = {"llm_base_url": "", "llm_model": ""}
    unsupported = client.put("/api/settings", json={**base, "ai_source": "agent", "ai_agent_id": "codex"})
    assert unsupported.status_code == 400
    missing = client.put("/api/settings", json={**base, "ai_source": "agent"})
    assert missing.status_code == 400
    assert client.get("/api/settings").json()["ai_source"] == "api"


def test_switching_source_keeps_api_key(client, agents_present):
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo",
        },
    )
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_model": "demo",
            "ai_source": "agent",
            "ai_agent_id": "claude",
        },
    )
    back = client.put(
        "/api/settings",
        json={"llm_base_url": "https://example.test/v1", "llm_model": "demo", "ai_source": "api"},
    ).json()
    assert back["llm_key_set"] is True
    assert back["ai_ready"] is True
    assert back["ai_label"] == "API 密钥"


def test_agents_endpoint_marks_unconfirmed_agents(client, agents_present):
    body = client.get("/api/ai/agents").json()
    items = {item["id"]: item for item in body["agents"]}
    assert items["claude"]["usable"] is True
    assert items["claude"]["supports_images"] is True
    assert items["codex"]["usable"] is False
    assert items["codex"]["note"] == textgen.UNCONFIRMED_NOTE
    assert items["pi"]["usable"] is False
    assert body["default_agent_id"] == "claude"
    options = client.get("/api/ai/agent-options", params={"harness_id": "claude"}).json()
    assert {item["id"] for item in options["models"]} >= {"opus", "sonnet"}
    assert client.get("/api/ai/agent-options", params={"harness_id": "codex"}).json()["models"] == []
    assert client.post("/api/ai/cancel").json() == {"cancelled": 0}


def _use_agent(client, agent_id: str = "claude") -> None:
    saved = client.put(
        "/api/settings",
        json={"llm_base_url": "", "llm_model": "", "ai_source": "agent", "ai_agent_id": agent_id},
    )
    assert saved.status_code == 200


def test_extract_goes_through_agent_with_image(client, agents_present, monkeypatch):
    _use_agent(client)
    captured: dict = {}

    def fake_run(agent_id, prompt, images, model, effort):
        captured.update(agent_id=agent_id, prompt=prompt, images=images)
        return DRAFT_JSON

    monkeypatch.setattr(llm, "run_text_agent", fake_run)
    response = client.post(
        "/api/extract",
        data={"text": "改导航"},
        files={"images": ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert response.status_code == 200
    assert response.json()["projects"][0]["name"] == "网站改版"
    assert captured["agent_id"] == "claude"
    assert "【材料】" in captured["prompt"] and "改导航" in captured["prompt"]
    assert captured["images"][0][0] == "image/png"
    logs = list_llm_logs()
    assert logs[0]["base_url"] == "agent:claude"


def test_extract_agent_without_vision_rejects_image(client, monkeypatch):
    monkeypatch.setattr(
        textgen,
        "list_harnesses",
        lambda: _agent_infos(("cursor", "Cursor Agent", True)),
    )
    fake_infos = HarnessInfo("cursor", "Cursor Agent", True, "", "")
    monkeypatch.setattr(
        textgen,
        "get_harness",
        lambda wanted: type("H", (), {"detect": lambda self: fake_infos, "display_name": "Cursor Agent"})(),
    )
    _use_agent(client, "cursor")
    response = client.post(
        "/api/extract",
        data={"text": "看图"},
        files={"images": ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert response.status_code == 400
    assert "不能读取图片" in response.json()["detail"]


def test_extract_reports_unavailable_agent(client, monkeypatch):
    monkeypatch.setattr(
        textgen,
        "get_harness",
        lambda wanted: type(
            "H",
            (),
            {
                "display_name": "Claude Code",
                "detect": lambda self: HarnessInfo("claude", "Claude Code", False, "未检测到官方 Claude Code CLI。", ""),
            },
        )(),
    )
    _use_agent(client)
    response = client.post("/api/extract", json={"text": "明天改导航"})
    assert response.status_code == 400
    assert "未检测到" in response.json()["detail"]


def test_extract_agent_error_message_is_returned(client, agents_present, monkeypatch):
    _use_agent(client)

    def boom(*_args, **_kwargs):
        raise textgen.TextAgentError("Claude Code 未登录")

    monkeypatch.setattr(llm, "run_text_agent", boom)
    response = client.post("/api/extract", json={"text": "明天改导航"})
    assert response.status_code == 400
    assert "Claude Code 未登录" in response.json()["detail"]


def test_weekly_report_uses_agent(client, agents_present, monkeypatch):
    _use_agent(client)
    created = client.post("/api/tasks", json={"title": "写周报素材"}).json()
    client.patch(f"/api/tasks/{created['id']}", json={"status": "done"})
    captured: dict = {}

    def fake_run(agent_id, prompt, images, model, effort):
        captured["prompt"] = prompt
        return "周报由 Agent 生成"

    monkeypatch.setattr(llm, "run_text_agent", fake_run)
    response = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [created["id"]], "mode": "ai", "prompt": "按项目分组"},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "周报由 Agent 生成"
    assert "按项目分组" in captured["prompt"] and "写周报素材" in captured["prompt"]


def test_legacy_vault_without_ai_columns_migrates_to_api(client):
    with connect() as conn:
        for column in ("ai_source", "ai_agent_id", "ai_agent_model", "ai_agent_effort"):
            conn.execute(f"ALTER TABLE account_settings DROP COLUMN {column}")
        from app.core.db import init_schema

        init_schema(conn)
    assert client.get("/api/settings").json()["ai_source"] == "api"
