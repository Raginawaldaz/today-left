from __future__ import annotations

from pathlib import Path

import pytest

from app.desktop import (
    DesktopApi,
    find_free_port,
    is_safe_weekly_export_filename,
    write_weekly_report_file,
)
from app.paths import is_frozen, static_dir

SAFE_NAME = "weekly-report-2026-12-21_2026-12-27.txt"
REPORT_TEXT = "本周完成事项"


def test_static_dir_exists():
    assert (static_dir() / "index.html").exists()
    assert is_frozen() is False


def test_find_free_port():
    port = find_free_port()
    assert 1024 <= port <= 65535


def test_safe_weekly_export_filename():
    assert is_safe_weekly_export_filename(SAFE_NAME) is True
    assert is_safe_weekly_export_filename("../evil.txt") is False
    assert is_safe_weekly_export_filename("folder/report.txt") is False
    assert is_safe_weekly_export_filename("folder\\report.txt") is False
    assert is_safe_weekly_export_filename("report.md") is False
    assert is_safe_weekly_export_filename(".txt") is False
    assert is_safe_weekly_export_filename("") is False


def test_write_weekly_report_file(tmp_path: Path):
    written = write_weekly_report_file(tmp_path, SAFE_NAME, REPORT_TEXT)
    assert written == (tmp_path / SAFE_NAME).resolve()
    assert written.read_text(encoding="utf-8") == REPORT_TEXT


def test_write_weekly_report_file_overwrites(tmp_path: Path):
    target = tmp_path / SAFE_NAME
    target.write_text("旧内容", encoding="utf-8")
    write_weekly_report_file(tmp_path, SAFE_NAME, REPORT_TEXT)
    assert target.read_text(encoding="utf-8") == REPORT_TEXT


def test_write_weekly_report_file_rejects_bad_name(tmp_path: Path):
    with pytest.raises(ValueError, match="文件名"):
        write_weekly_report_file(tmp_path, "../evil.txt", REPORT_TEXT)
    assert list(tmp_path.iterdir()) == []


def test_write_weekly_report_file_missing_directory(tmp_path: Path):
    missing = tmp_path / "missing"
    with pytest.raises(FileNotFoundError, match="目录"):
        write_weekly_report_file(missing, SAFE_NAME, REPORT_TEXT)


def test_export_weekly_report_writes_selected_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.desktop._choose_export_directory", lambda: str(tmp_path))
    result = DesktopApi().export_weekly_report(SAFE_NAME, REPORT_TEXT)
    assert result["ok"] is True
    assert Path(str(result["path"])).read_text(encoding="utf-8") == REPORT_TEXT


def test_export_weekly_report_cancelled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.desktop._choose_export_directory", lambda: None)
    result = DesktopApi().export_weekly_report(SAFE_NAME, REPORT_TEXT)
    assert result == {"ok": False, "cancelled": True}


def test_choose_git_repo_directory_returns_path(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.desktop._choose_directory", lambda: r"D:\repos\demo")
    result = DesktopApi().choose_git_repo_directory()
    assert result == {"ok": True, "path": r"D:\repos\demo"}


def test_choose_git_repo_directory_cancelled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.desktop._choose_directory", lambda: None)
    result = DesktopApi().choose_git_repo_directory()
    assert result == {"ok": False, "cancelled": True}


def test_choose_git_repo_directory_failed(monkeypatch: pytest.MonkeyPatch):
    def boom() -> str:
        raise RuntimeError("dialog failed")

    monkeypatch.setattr("app.desktop._choose_directory", boom)
    result = DesktopApi().choose_git_repo_directory()
    assert result == {"ok": False}


def test_export_weekly_report_rejects_unsafe_name(monkeypatch: pytest.MonkeyPatch):
    called = {"dialog": False}

    def boom() -> str:
        called["dialog"] = True
        return "unused"

    monkeypatch.setattr("app.desktop._choose_export_directory", boom)
    result = DesktopApi().export_weekly_report("../evil.txt", REPORT_TEXT)
    assert result == {"ok": False}
    assert called["dialog"] is False
