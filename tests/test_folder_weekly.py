"""关联普通文件夹、任务文件记录与周报读取文档内容。"""

from __future__ import annotations

import json
import os
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest

from app.agent import dispatch
from app.agent.file_changes import (
    CHANGE_CREATED,
    CHANGE_MODIFIED,
    CHANGES_MAX,
    DirSnapshot,
    FileChange,
    diff_snapshots,
    take_snapshot,
)
from app.agent.job import (
    STATUS_RUNNING,
    job_snapshot,
    reset_job_runner_for_tests,
    start_job,
)
from app.agent.registry import set_harnesses_for_tests
from app.services import doc_text, folder_reader
from tests.fakes import FakeHarness
from tests.test_weekly_report import _complete, _configure_llm, _patch_llm

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_BODY = "春节介绍正文标记XYZ"


def _touch(path: Path, content: str = "x", day: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if day:
        stamp = datetime.fromisoformat(f"{day}T12:00:00").timestamp()
        os.utime(path, (stamp, stamp))
    return path


def _zip(path: Path, parts: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return path


def _docx(path: Path, *paragraphs: str) -> Path:
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    xml = f'<w:document xmlns:w="{WORD_NS}"><w:body>{body}</w:body></w:document>'
    return _zip(path, {"word/document.xml": xml})


# ---------- folder_reader ----------


def test_scan_folder_skips_noise(tmp_path: Path):
    _touch(tmp_path / "a.docx")
    _touch(tmp_path / "sub" / "b.txt")
    _touch(tmp_path / ".secret.txt")
    _touch(tmp_path / "~$a.docx")
    _touch(tmp_path / "link.lnk")
    _touch(tmp_path / "node_modules" / "x.js")
    _touch(tmp_path / ".git" / "config")
    scanned = folder_reader.scan_folder(str(tmp_path))
    assert scanned.complete is True
    assert {item.rel for item in scanned.entries} == {"a.docx", "sub/b.txt"}


def test_scan_folder_limits_and_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for index in range(4):
        _touch(tmp_path / f"f{index}.txt")
    monkeypatch.setattr(folder_reader, "SCAN_MAX_FILES", 2)
    capped = folder_reader.scan_folder(str(tmp_path))
    assert capped.complete is False
    assert capped.warning == folder_reader.MSG_TOO_MANY
    missing = folder_reader.scan_folder(str(tmp_path / "nope"))
    assert missing.complete is False
    assert missing.warning == folder_reader.MSG_FOLDER_MISSING


def test_list_folder_files_by_date_and_exclude(tmp_path: Path):
    old = _touch(tmp_path / "old.txt", day="2026-12-20")
    _touch(tmp_path / "mid.txt", day="2026-12-21")
    listed = folder_reader.list_folder_files(str(tmp_path), ["2026-12-20", "2026-12-21"])
    assert [item.name for item in listed["files"]] == ["mid.txt", "old.txt"]
    assert all(item.kind == folder_reader.KIND_MODIFIED for item in listed["files"])
    skipped = folder_reader.list_folder_files(
        str(tmp_path), ["2026-12-20"], exclude_paths={str(old)}
    )
    assert skipped["files"] == []
    counts = folder_reader.count_folder_files_by_day(str(tmp_path), {"2026-12-21"})
    assert counts == {"2026-12-21": 1}


def test_new_file_is_marked_created(tmp_path: Path):
    _touch(tmp_path / "fresh.txt")
    today = date.today().isoformat()
    listed = folder_reader.list_folder_files(str(tmp_path), [today])
    assert [item.kind for item in listed["files"]] == [folder_reader.KIND_NEW]


def test_file_entry_rejects_escape_and_hidden(tmp_path: Path):
    root = tmp_path / "root"
    _touch(root / "ok.txt")
    _touch(root / ".hidden.txt")
    _touch(root / "node_modules" / "dep.txt")
    _touch(tmp_path / "outside.txt")
    assert folder_reader.file_entry_in_folder(str(root), "ok.txt") is not None
    assert folder_reader.file_entry_in_folder(str(root), "../outside.txt") is None
    assert folder_reader.file_entry_in_folder(str(root), ".hidden.txt") is None
    assert folder_reader.file_entry_in_folder(str(root), "node_modules/dep.txt") is None
    assert folder_reader.file_entry_in_folder(str(root), "missing.txt") is None


# ---------- doc_text ----------


def test_extract_office_and_text_files(tmp_path: Path):
    docx = _docx(tmp_path / "a.docx", "春节介绍", "第二段")
    assert doc_text.extract_text(str(docx)) == "春节介绍\n第二段"

    sheet = (
        f'<worksheet xmlns="{SHEET_NS}"><sheetData>'
        '<row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
        "<row><c><v>12</v></c></row></sheetData></worksheet>"
    )
    strings = f'<sst xmlns="{SHEET_NS}"><si><t>姓名</t></si><si><t>销售额</t></si></sst>'
    xlsx = _zip(
        tmp_path / "b.xlsx",
        {"xl/sharedStrings.xml": strings, "xl/worksheets/sheet1.xml": sheet},
    )
    text = doc_text.extract_text(str(xlsx))
    assert "姓名\t销售额" in text
    assert "12" in text

    slide = (
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>年度计划</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    pptx = _zip(tmp_path / "c.pptx", {"ppt/slides/slide1.xml": slide})
    assert "年度计划" in doc_text.extract_text(str(pptx))

    gbk = tmp_path / "d.txt"
    gbk.write_bytes("中文内容".encode("gbk"))
    assert doc_text.extract_text(str(gbk)) == "中文内容"


def test_extract_rejects_unsafe_or_unsupported(tmp_path: Path):
    evil = _zip(
        tmp_path / "evil.docx",
        {"word/document.xml": '<!DOCTYPE x [<!ENTITY y "z">]><w:document xmlns:w="a"/>'},
    )
    assert doc_text.extract_text(str(evil)) == ""
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip")
    assert doc_text.extract_text(str(broken)) == ""
    pdf = _touch(tmp_path / "x.pdf", "%PDF")
    assert doc_text.extract_text(str(pdf)) == ""
    assert doc_text.is_readable("a.DOCX") is True
    assert doc_text.is_readable("a.pdf") is False


def test_extract_capture_supports_documents_and_text_pdf(tmp_path: Path, pdf_factory):
    note = _touch(tmp_path / "plan.txt", "明天完成首页")
    docx = _docx(tmp_path / "plan.docx", "季度计划", "拆分任务")
    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(pdf_factory("Quarterly roadmap"))
    assert doc_text.extract_capture_text(str(note)) == "明天完成首页"
    assert doc_text.extract_capture_text(str(docx)) == "季度计划\n拆分任务"
    assert "Quarterly roadmap" in doc_text.extract_capture_text(str(pdf))


def test_extract_capture_rejects_empty_broken_and_scanned_files(tmp_path: Path, pdf_factory):
    empty = _touch(tmp_path / "empty.txt", "")
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip")
    blank_pdf = tmp_path / "blank.pdf"
    blank_pdf.write_bytes(pdf_factory(None))
    broken_pdf = tmp_path / "broken.pdf"
    broken_pdf.write_bytes(b"not a pdf")

    with pytest.raises(doc_text.DocumentTextError, match="没有可提取"):
        doc_text.extract_capture_text(str(empty))
    with pytest.raises(doc_text.DocumentTextError, match="损坏"):
        doc_text.extract_capture_text(str(broken))
    with pytest.raises(doc_text.DocumentTextError, match="扫描件"):
        doc_text.extract_capture_text(str(blank_pdf))
    with pytest.raises(doc_text.DocumentTextError, match="损坏"):
        doc_text.extract_capture_text(str(broken_pdf))


def test_extract_capture_rejects_encrypted_and_long_pdf(tmp_path: Path, pdf_factory):
    encrypted = tmp_path / "encrypted.pdf"
    encrypted.write_bytes(pdf_factory(None, password="secret"))
    long_pdf = tmp_path / "long.pdf"
    long_pdf.write_bytes(pdf_factory(None, page_count=doc_text.MAX_PDF_PAGES + 1))

    with pytest.raises(doc_text.DocumentTextError, match="加密"):
        doc_text.extract_capture_text(str(encrypted))
    with pytest.raises(doc_text.DocumentTextError, match="100"):
        doc_text.extract_capture_text(str(long_pdf))


def test_content_budget_truncates(tmp_path: Path):
    big = _touch(tmp_path / "big.txt", "字" * 500)
    budget = doc_text.ContentBudget(total=120, per_file=80)
    first = budget.read(str(big))
    assert first.endswith(doc_text.TRUNCATED_MARK)
    assert len(first) <= 80 + len(doc_text.TRUNCATED_MARK)
    budget.read(str(big))
    assert budget.read(str(big)) == ""
    assert budget.truncated is True


# ---------- file_changes / job ----------


def test_diff_snapshots_detects_created_and_modified(tmp_path: Path):
    _touch(tmp_path / "keep.txt", "1")
    _touch(tmp_path / "edit.txt", "1")
    before = take_snapshot(str(tmp_path))
    _touch(tmp_path / "edit.txt", "longer content")
    _touch(tmp_path / "new.txt", "n")
    changes = diff_snapshots(before, take_snapshot(str(tmp_path)))
    by_name = {Path(item.path).name: item.source for item in changes}
    assert by_name == {"new.txt": CHANGE_CREATED, "edit.txt": CHANGE_MODIFIED}
    assert changes[0].source == CHANGE_CREATED


def test_diff_snapshots_caps_and_ignores_incomplete():
    after = DirSnapshot(files={f"/p/{index}.txt": (1, 1) for index in range(CHANGES_MAX + 5)})
    assert len(diff_snapshots(DirSnapshot(), after)) == CHANGES_MAX
    assert diff_snapshots(DirSnapshot(complete=False), after) == []


class _WritingHarness(FakeHarness):
    def __init__(self, filename: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.filename = filename

    def run(self, prompt, cwd, on_progress, timeout_s, options=None):
        (Path(cwd) / self.filename).write_text("生成内容", encoding="utf-8")
        return super().run(prompt, cwd, on_progress, timeout_s, options)


def _wait_job_done() -> None:
    import time

    deadline = time.time() + 3
    while time.time() < deadline:
        if job_snapshot()["status"] != STATUS_RUNNING:
            return
        time.sleep(0.02)
    raise AssertionError("任务未在时限内结束")


@pytest.fixture
def job_env():
    set_harnesses_for_tests(None)
    reset_job_runner_for_tests()
    yield
    reset_job_runner_for_tests()
    set_harnesses_for_tests(None)


def test_job_records_files_for_existing_task(tmp_path: Path, job_env):
    set_harnesses_for_tests([_WritingHarness("春节报告.docx")])
    seen: list[tuple[int, list[FileChange]]] = []
    start_job("fake", "做事", str(tmp_path), 7, on_files=lambda tid, ch: seen.append((tid, ch)))
    _wait_job_done()
    assert len(seen) == 1
    assert seen[0][0] == 7
    assert [(Path(c.path).name, c.source) for c in seen[0][1]] == [("春节报告.docx", CHANGE_CREATED)]


def test_job_records_files_even_when_failed(tmp_path: Path, job_env):
    set_harnesses_for_tests([_WritingHarness("半成品.txt", error="执行失败")])
    seen: list[int] = []
    start_job("fake", "做事", str(tmp_path), 9, on_files=lambda tid, _ch: seen.append(tid))
    _wait_job_done()
    assert seen == [9]


def test_job_uses_recorded_task_id_for_prompt(tmp_path: Path, job_env):
    set_harnesses_for_tests([_WritingHarness("临时.txt")])
    seen: list[int] = []
    start_job(
        "fake",
        "做事",
        str(tmp_path),
        None,
        on_success=lambda _text: 42,
        on_files=lambda tid, _ch: seen.append(tid),
    )
    _wait_job_done()
    assert seen == [42]


def test_job_without_task_id_skips_recording(tmp_path: Path, job_env):
    set_harnesses_for_tests([_WritingHarness("无主.txt")])
    seen: list[int] = []
    start_job("fake", "做事", str(tmp_path), None, on_files=lambda tid, _ch: seen.append(tid))
    _wait_job_done()
    assert seen == []


# ---------- API ----------


def _bind(client, folder: Path, name: str = "文档项目") -> dict:
    created = client.post("/api/projects", json={"name": name, "git_repo_path": str(folder)})
    assert created.status_code == 201, created.text
    return created.json()


def test_plain_folder_weekly_files_and_content(client, tmp_path: Path, monkeypatch):
    folder = tmp_path / "docs"
    _docx(folder / "report.docx", DOC_BODY)
    project = _bind(client, folder)
    today = date.today().isoformat()

    dates = client.get("/api/weekly-report/dates", params={"start": today, "end": today})
    row = {item["date"]: item for item in dates.json()["dates"]}[today]
    assert row["file_count"] == 1

    listed = client.post("/api/weekly-report/tasks", json={"dates": [today]}).json()
    entry = listed["git_projects"][0]
    assert entry["project_id"] == project["id"]
    assert entry["kind"] == "folder"
    assert entry["commits"] == []
    assert [item["rel"] for item in entry["files"]] == ["report.docx"]
    assert entry["files"][0]["readable"] is True
    assert str(tmp_path) not in json.dumps(entry["files"], ensure_ascii=False)

    selection = {"project_id": project["id"], "paths": ["report.docx", "../x.txt"], "read_paths": ["report.docx"]}
    plain = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [], "folder_files": [selection], "dates": [today], "mode": "plain"},
    )
    assert plain.status_code == 200
    assert "report.docx" in plain.json()["text"]
    assert "文档项目" in plain.json()["text"]
    assert DOC_BODY not in plain.json()["text"]

    _configure_llm(client)
    captured: dict = {}
    _patch_llm(monkeypatch, captured)
    ai = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [], "folder_files": [selection], "dates": [today], "mode": "ai", "prompt": ""},
    )
    assert ai.status_code == 200
    material = captured["messages"][1]["content"]
    assert "report.docx" in material
    assert DOC_BODY in material
    assert str(tmp_path) not in material

    unread = dict(selection, read_paths=[])
    captured.clear()
    _patch_llm(monkeypatch, captured)
    client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [], "folder_files": [unread], "dates": [today], "mode": "ai"},
    )
    assert DOC_BODY not in captured["messages"][1]["content"]


def test_folder_selection_outside_folder_is_rejected(client, tmp_path: Path):
    folder = tmp_path / "docs"
    _touch(folder / "ok.txt")
    _touch(tmp_path / "secret.txt", "秘密")
    project = _bind(client, folder)
    rejected = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [],
            "folder_files": [{"project_id": project["id"], "paths": ["../secret.txt"], "read_paths": ["../secret.txt"]}],
            "mode": "plain",
        },
    )
    assert rejected.status_code == 400


def test_unassigned_folder_flow(client, tmp_path: Path):
    folder = tmp_path / "loose"
    _touch(folder / "note.txt")
    today = date.today().isoformat()
    assert client.get("/api/weekly-report/unassigned-folder").json() == {"path": ""}
    bad = client.put("/api/weekly-report/unassigned-folder", json={"path": str(tmp_path / "missing")})
    assert bad.status_code == 400
    saved = client.put("/api/weekly-report/unassigned-folder", json={"path": str(folder)})
    assert saved.status_code == 200
    assert Path(saved.json()["path"]).resolve() == folder.resolve()

    listed = client.post("/api/weekly-report/tasks", json={"dates": [today]}).json()
    assert [(item["project_id"], item["project_name"]) for item in listed["git_projects"]] == [(0, "无项目")]
    assert listed["git_projects"][0]["files"][0]["name"] == "note.txt"

    plain = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [],
            "folder_files": [{"project_id": 0, "paths": ["note.txt"]}],
            "dates": [today],
            "mode": "plain",
        },
    )
    assert plain.status_code == 200
    assert "【无项目】" in plain.json()["text"]
    assert "note.txt" in plain.json()["text"]

    _bind(client, folder, name="同一文件夹")
    shared = client.post("/api/weekly-report/tasks", json={"dates": [today]}).json()
    assert [item["project_name"] for item in shared["git_projects"]] == ["同一文件夹"]

    cleared = client.put("/api/weekly-report/unassigned-folder", json={"path": ""})
    assert cleared.json() == {"path": ""}


def test_task_files_api_and_weekly_material(client, tmp_path: Path, monkeypatch):
    folder = tmp_path / "work"
    linked = _docx(folder / "春节介绍报告.docx", DOC_BODY)
    task = _complete(client, "写春节介绍报告")
    today = date.today().isoformat()

    assert client.get("/api/tasks/9999/files").status_code == 404
    missing = client.post(f"/api/tasks/{task['id']}/files", json={"path": str(folder / "none.docx")})
    assert missing.status_code == 400
    added = client.post(f"/api/tasks/{task['id']}/files", json={"path": str(linked)})
    assert added.status_code == 201
    item = added.json()
    assert item["name"] == "春节介绍报告.docx"
    assert item["source"] == "manual"
    assert item["exists"] is True
    again = client.post(f"/api/tasks/{task['id']}/files", json={"path": str(linked)})
    assert again.json()["id"] == item["id"]
    assert len(client.get(f"/api/tasks/{task['id']}/files").json()) == 1

    _bind(client, folder)
    listed = client.post("/api/weekly-report/tasks", json={"dates": [today]}).json()
    assert listed["tasks"][0]["files"] == [
        {"id": item["id"], "name": "春节介绍报告.docx", "source": "manual", "readable": True}
    ]
    assert listed["git_projects"][0]["files"] == []

    plain = client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [task["id"]], "task_file_read_ids": [item["id"]], "mode": "plain"},
    )
    assert "相关文件：春节介绍报告.docx（手动关联）" in plain.json()["text"]
    assert DOC_BODY not in plain.json()["text"]

    _configure_llm(client)
    captured: dict = {}
    _patch_llm(monkeypatch, captured)
    client.post(
        "/api/weekly-report/generate",
        json={"task_ids": [task["id"]], "task_file_read_ids": [item["id"]], "mode": "ai"},
    )
    material = captured["messages"][1]["content"]
    assert "春节介绍报告.docx" in material
    assert DOC_BODY in material
    assert str(tmp_path) not in material

    removed = client.delete(f"/api/tasks/{task['id']}/files/{item['id']}")
    assert removed.status_code == 204
    assert linked.exists()
    assert client.delete(f"/api/tasks/{task['id']}/files/{item['id']}").status_code == 404


def test_task_file_limit_and_agent_recording(client, tmp_path: Path):
    task = client.post("/api/tasks", json={"title": "记录文件"}).json()
    created = _touch(tmp_path / "out.txt")
    dispatch._record_task_files(task["id"], [FileChange(str(created), CHANGE_CREATED)])
    files = client.get(f"/api/tasks/{task['id']}/files").json()
    assert [(item["name"], item["source"]) for item in files] == [("out.txt", "created")]
    # 手动添加同一个文件时，来源升级为手动关联
    client.post(f"/api/tasks/{task['id']}/files", json={"path": str(created)})
    assert client.get(f"/api/tasks/{task['id']}/files").json()[0]["source"] == "manual"

    for index in range(60):
        _touch(tmp_path / f"many{index}.txt")
        dispatch._record_task_files(
            task["id"], [FileChange(str(tmp_path / f"many{index}.txt"), CHANGE_CREATED)]
        )
    assert len(client.get(f"/api/tasks/{task['id']}/files").json()) == 50
    over = client.post(f"/api/tasks/{task['id']}/files", json={"path": str(_touch(tmp_path / "z.txt"))})
    assert over.status_code == 400


def test_task_files_require_login(raw_client):
    assert raw_client.get("/api/tasks/1/files").status_code == 401
    assert raw_client.get("/api/weekly-report/unassigned-folder").status_code == 401
