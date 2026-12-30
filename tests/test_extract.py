from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

from app.routers import extract as extract_module
from app.services import doc_text, llm


DRAFT_JSON = """
{"projects":[{"name":"网站改版","summary":"首页重做","tasks":[
  {"title":"改导航","detail":"","priority":"high","due_date":null}
]}]}
"""


def _configure(client, vision: bool = False):
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo-model",
            "llm_supports_vision": vision,
        },
    )


def _docx_bytes(body: str) -> bytes:
    content = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{body}</w:t></w:r></w:p></w:body></w:document>"
    )
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("word/document.xml", content)
    return output.getvalue()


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


def test_extract_document_without_vision(client, monkeypatch, pdf_factory):
    _configure(client)
    captured = {}

    def fake_complete(messages):
        captured["messages"] = messages
        return DRAFT_JSON

    monkeypatch.setattr(llm, "complete_json", fake_complete)
    files = [
        ("documents", ("plan.txt", "明天整理季度计划".encode(), "text/plain")),
        ("documents", ("brief.pdf", pdf_factory("PDF body without vision"), "application/pdf")),
    ]
    response = client.post("/api/extract", files=files)
    assert response.status_code == 200
    content = captured["messages"][1]["content"]
    assert isinstance(content, str)
    assert "【文档：plan.txt】" in content
    assert "明天整理季度计划" in content
    assert "PDF body without vision" in content


def test_extract_mixes_text_documents_and_image(client, monkeypatch, pdf_factory):
    _configure(client, vision=True)
    captured = {}

    def fake_complete(messages):
        captured["messages"] = messages
        return DRAFT_JSON

    monkeypatch.setattr(llm, "complete_json", fake_complete)
    files = [
        ("images", ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")),
        ("documents", ("notes.docx", _docx_bytes("Word 文档正文"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ("documents", ("brief.pdf", pdf_factory("PDF roadmap body"), "application/pdf")),
    ]
    response = client.post("/api/extract", data={"text": "手动输入事项"}, files=files)
    assert response.status_code == 200
    content = captured["messages"][1]["content"]
    assert isinstance(content, list)
    assert "手动输入事项" in content[0]["text"]
    assert "【文档：notes.docx】" in content[0]["text"]
    assert "Word 文档正文" in content[0]["text"]
    assert "【文档：brief.pdf】" in content[0]["text"]
    assert "PDF roadmap body" in content[0]["text"]
    assert content[1]["type"] == "image_url"


def test_extract_document_errors_do_not_call_llm(client, monkeypatch, pdf_factory):
    _configure(client)
    called = False

    def fake_complete(messages):
        nonlocal called
        called = True
        return DRAFT_JSON

    monkeypatch.setattr(llm, "complete_json", fake_complete)
    bad_documents = [
        ("report.doc", b"legacy", "application/msword"),
        ("empty.txt", b"", "text/plain"),
        ("broken.docx", b"not a zip", "application/zip"),
        ("broken.pdf", b"not a pdf", "application/pdf"),
        ("scan.pdf", pdf_factory(None), "application/pdf"),
        ("encrypted.pdf", pdf_factory(None, password="secret"), "application/pdf"),
    ]
    for name, data, mime in bad_documents:
        response = client.post(
            "/api/extract",
            files={"documents": (name, data, mime)},
        )
        assert response.status_code == 400, name
        assert name in response.json()["detail"]

    too_many = [("documents", (f"{index}.txt", b"todo", "text/plain")) for index in range(5)]
    response = client.post("/api/extract", files=too_many)
    assert response.status_code == 400
    assert "4" in response.json()["detail"]

    mixed = [
        ("documents", ("todo.txt", b"todo", "text/plain")),
        ("images", ("shot.png", b"\x89PNG\r\n\x1a\n", "image/png")),
    ]
    response = client.post("/api/extract", files=mixed)
    assert response.status_code == 400
    assert called is False


def test_extract_documents_enforce_text_and_total_budget(client, monkeypatch):
    _configure(client)
    captured = {}
    def fake_complete(messages):
        captured["messages"] = messages
        return DRAFT_JSON

    monkeypatch.setattr(llm, "complete_json", fake_complete)
    response = client.post(
        "/api/extract",
        data={"text": "字" * 20001},
        files={"documents": ("part.txt", b"todo", "text/plain")},
    )
    assert response.status_code == 400

    files = [("documents", (f"part-{index}.txt", b"x" * 5000, "text/plain")) for index in range(4)]
    response = client.post("/api/extract", data={"text": "有效"}, files=files)
    assert response.status_code == 200
    content = captured["messages"][1]["content"]
    sections = [part.split("\n", 1)[1] for part in content.split("\n\n") if part.startswith("【文档：")]
    assert len(sections) == 4
    assert sum(len(section) for section in sections) <= doc_text.TOTAL_CHARS + 4 * len(doc_text.TRUNCATED_MARK)


def test_extract_document_uses_safe_temporary_paths(client, monkeypatch):
    _configure(client)
    captured = {}
    targets: list[Path] = []
    original = extract_module._write_and_extract

    def spy(data: bytes, target: Path, limit: int) -> str:
        targets.append(target)
        return original(data, target, limit)

    monkeypatch.setattr(extract_module, "_write_and_extract", spy)
    def fake_complete(messages):
        captured["messages"] = messages
        return DRAFT_JSON

    monkeypatch.setattr(llm, "complete_json", fake_complete)
    response = client.post(
        "/api/extract",
        files={"documents": ("../../escape.txt", b"safe content", "text/plain")},
    )
    assert response.status_code == 200
    content = captured["messages"][1]["content"]
    assert "【文档：escape.txt】" in content
    assert "../../escape" not in content
    assert len(targets) == 1
    assert targets[0].parent.name.startswith("today-left-extract-")
    assert not targets[0].parent.exists()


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
