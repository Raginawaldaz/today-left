from __future__ import annotations

from app.services import llm


DRAFT_JSON = """
{"projects":[{"name":"网站改版","summary":"首页重做","tasks":[
  {"title":"改导航","detail":"","priority":"high","due_date":null}
]}]}
"""


def _configure(client):
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )


def test_extract_requires_llm(client):
    response = client.post("/api/extract", json={"text": "明天改导航"})
    assert response.status_code == 400
    assert "设置" in response.json()["detail"]


def test_extract_and_import(client, monkeypatch):
    _configure(client)
    monkeypatch.setattr(llm, "complete_json", lambda messages: DRAFT_JSON)
    extracted = client.post("/api/extract", json={"text": "网站改版：改导航"})
    assert extracted.status_code == 200
    draft = extracted.json()
    assert draft["projects"][0]["name"] == "网站改版"
    assert draft["projects"][0]["tasks"][0]["title"] == "改导航"

    imported = client.post("/api/import", json=draft)
    assert imported.status_code == 200
    assert imported.json()["created_tasks"] == 1
    today = client.get("/api/today").json()
    titles = [item["title"] for item in today["in_progress"]]
    assert "改导航" in titles


def test_extract_retries_then_fails(client, monkeypatch):
    _configure(client)
    monkeypatch.setattr(llm, "complete_json", lambda messages: "这不是 JSON")
    response = client.post("/api/extract", json={"text": "随便写点"})
    assert response.status_code == 400
    assert client.get("/api/tasks").json() == []


def test_extract_rejects_image_without_vision(client, monkeypatch):
    _configure(client)
    monkeypatch.setattr(llm, "complete_json", lambda messages: DRAFT_JSON)
    response = client.post(
        "/api/extract",
        data={"text": "看截图"},
        files={"images": ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert response.status_code == 400
    assert "图片" in response.json()["detail"]


def test_extract_accepts_image_when_vision_enabled(client, monkeypatch):
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo-model",
            "llm_supports_vision": True,
        },
    )
    captured = {}

    def fake_complete(messages):
        captured["messages"] = messages
        return DRAFT_JSON

    monkeypatch.setattr(llm, "complete_json", fake_complete)
    response = client.post(
        "/api/extract",
        data={"text": ""},
        files={"images": ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert response.status_code == 200
    content = captured["messages"][1]["content"]
    assert isinstance(content, list)
    assert content[1]["type"] == "image_url"


def test_extract_rejects_bad_image_type(client):
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo-model",
            "llm_supports_vision": True,
        },
    )
    response = client.post(
        "/api/extract",
        data={"text": "看附件"},
        files={"images": ("note.gif", b"GIF89a", "image/gif")},
    )
    assert response.status_code == 400


def test_import_rolls_back(client):
    project = client.post("/api/projects", json={"name": "保留项目"}).json()
    response = client.post(
        "/api/import",
        json={
            "projects": [
                {
                    "name": "新项目",
                    "summary": "",
                    "tasks": [{"title": "先写一条", "detail": "", "priority": "medium", "due_date": None}],
                },
                {
                    "name": "坏项目",
                    "summary": "",
                    "existing_id": 999,
                    "tasks": [{"title": "不该留下", "detail": "", "priority": "medium", "due_date": None}],
                },
            ]
        },
    )
    assert response.status_code == 400
    names = [item["name"] for item in client.get("/api/projects").json()]
    assert names == ["保留项目"]
    assert client.get("/api/tasks").json() == []
    assert project["name"] == "保留项目"
