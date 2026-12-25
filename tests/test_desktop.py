from __future__ import annotations

from pathlib import Path

import pytest

from app.core.desktop import (
    APP_USER_MODEL_ID,
    SUMMARY_POPUP_TITLE,
    DesktopApi,
    deliver_due_reminder,
    deliver_summary,
    find_free_port,
    is_safe_weekly_export_filename,
    set_windows_app_user_model_id,
    write_weekly_report_file,
)
from app.core.paths import is_frozen, static_dir

SAFE_NAME = "weekly-report-2026-12-21_2026-12-27.txt"
REPORT_TEXT = "本周完成事项"


def test_static_dir_exists():
    assert (static_dir() / "index.html").exists()
    assert is_frozen() is False


def test_brand_mark_uses_sheep_png() -> None:
    brand = static_dir() / "brand.png"
    index_html = (static_dir() / "index.html").read_text(encoding="utf-8")
    style_css = (static_dir() / "css" / "style.css").read_text(encoding="utf-8")
    assert brand.is_file()
    assert brand.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert 'href="/static/brand.png"' in index_html
    assert 'url("/static/brand.png")' in style_css


def test_set_windows_app_user_model_id_skips_other_platforms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = {"set": False}

    def boom(_app_id: str) -> int:
        called["set"] = True
        return 0

    monkeypatch.setattr("app.core.desktop.sys.platform", "linux")
    monkeypatch.setattr(
        "app.core.desktop.ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID",
        boom,
        raising=False,
    )
    set_windows_app_user_model_id()
    assert called["set"] is False


def test_set_windows_app_user_model_id_sets_today_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: dict[str, str] = {}

    def fake_set(app_id: str) -> int:
        called["id"] = app_id
        return 0

    monkeypatch.setattr("app.core.desktop.sys.platform", "win32")
    monkeypatch.setattr(
        "app.core.desktop.ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID",
        fake_set,
    )
    set_windows_app_user_model_id()
    assert called["id"] == APP_USER_MODEL_ID


def test_set_windows_app_user_model_id_logs_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_set(_app_id: str) -> int:
        return 1

    monkeypatch.setattr("app.core.desktop.sys.platform", "win32")
    monkeypatch.setattr(
        "app.core.desktop.ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID",
        fake_set,
    )
    set_windows_app_user_model_id()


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
    monkeypatch.setattr("app.core.desktop._choose_export_directory", lambda: str(tmp_path))
    result = DesktopApi().export_weekly_report(SAFE_NAME, REPORT_TEXT)
    assert result["ok"] is True
    assert Path(str(result["path"])).read_text(encoding="utf-8") == REPORT_TEXT


def test_export_weekly_report_cancelled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.core.desktop._choose_export_directory", lambda: None)
    result = DesktopApi().export_weekly_report(SAFE_NAME, REPORT_TEXT)
    assert result == {"ok": False, "cancelled": True}


def test_choose_git_repo_directory_returns_path(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.core.desktop._choose_directory", lambda: r"D:\repos\demo")
    result = DesktopApi().choose_git_repo_directory()
    assert result == {"ok": True, "path": r"D:\repos\demo"}


def test_choose_git_repo_directory_cancelled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.core.desktop._choose_directory", lambda: None)
    result = DesktopApi().choose_git_repo_directory()
    assert result == {"ok": False, "cancelled": True}


def test_choose_git_repo_directory_failed(monkeypatch: pytest.MonkeyPatch):
    def boom() -> str:
        raise RuntimeError("dialog failed")

    monkeypatch.setattr("app.core.desktop._choose_directory", boom)
    result = DesktopApi().choose_git_repo_directory()
    assert result == {"ok": False}


def test_set_pet_enabled_rejects_non_bool() -> None:
    result = DesktopApi().set_pet_enabled("yes")
    assert result["ok"] is False


def test_set_pet_enabled_updates_pref(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    result = DesktopApi().set_pet_enabled(False)
    assert result == {"ok": True, "pet_enabled": False}


def test_set_pet_size_rejects_non_int() -> None:
    result = DesktopApi().set_pet_size("96")
    assert result["ok"] is False


def test_set_pet_size_updates_pref(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    result = DesktopApi().set_pet_size(96)
    assert result == {"ok": True, "pet_size": 96}
    rejected = DesktopApi().set_pet_size(40)
    assert rejected["ok"] is False
    assert rejected["pet_size"] == 96


class FakeRecenterPet:
    """记录回到中间调用次数的假桌宠编排。"""

    def __init__(self, ok: bool) -> None:
        self.ok = ok
        self.calls = 0

    def recenter(self) -> bool:
        self.calls += 1
        return self.ok


def test_recenter_pet_without_desktop() -> None:
    assert DesktopApi().recenter_pet() == {"ok": False}


def test_recenter_pet_calls_desktop() -> None:
    pet = FakeRecenterPet(True)
    api = DesktopApi()
    api.bind_pet(pet)
    assert api.recenter_pet() == {"ok": True}
    assert pet.calls == 1
    failed = FakeRecenterPet(False)
    api.bind_pet(failed)
    assert api.recenter_pet() == {"ok": False}


def test_export_weekly_report_rejects_unsafe_name(monkeypatch: pytest.MonkeyPatch):
    called = {"dialog": False}

    def boom() -> str:
        called["dialog"] = True
        return "unused"

    monkeypatch.setattr("app.core.desktop._choose_export_directory", boom)
    result = DesktopApi().export_weekly_report("../evil.txt", REPORT_TEXT)
    assert result == {"ok": False}
    assert called["dialog"] is False


class FakeSpeakPet:
    def __init__(self, visible: bool) -> None:
        self.visible = visible
        self.spoken: list[str] = []

    def speak_due_reminder(self, text: str) -> bool:
        if not self.visible:
            return False
        self.spoken.append(text)
        return True


def test_deliver_due_reminder_speaks_when_pet_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    pet = FakeSpeakPet(True)
    popped: list[str] = []
    monkeypatch.setattr("app.core.desktop.time.sleep", lambda _seconds: None)
    monkeypatch.setattr("app.core.desktop.show_due_popup", lambda text: popped.append(text))
    deliver_due_reminder("写周报还有1小时，记得做", pet)
    assert pet.spoken == ["写周报还有1小时，记得做"]
    assert popped == []


def test_deliver_due_reminder_pops_when_pet_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    pet = FakeSpeakPet(False)
    popped: list[str] = []
    monkeypatch.setattr("app.core.desktop.show_due_popup", lambda text: popped.append(text))
    deliver_due_reminder("写周报还有半小时，记得做", pet)
    assert pet.spoken == []
    assert popped == ["写周报还有半小时，记得做"]


def test_deliver_summary_speaks_when_pet_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    pet = FakeSpeakPet(True)
    popped: list[tuple[str, str]] = []
    monkeypatch.setattr("app.core.desktop.time.sleep", lambda _seconds: None)
    monkeypatch.setattr(
        "app.core.desktop.show_due_popup",
        lambda text, title="": popped.append((text, title)),
    )
    deliver_summary("今天还差 1 件：写周报", pet)
    assert pet.spoken == ["今天还差 1 件：写周报"]
    assert popped == []


def test_deliver_summary_pops_with_summary_title(monkeypatch: pytest.MonkeyPatch) -> None:
    popped: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.core.desktop.show_due_popup",
        lambda text, title="": popped.append((text, title)),
    )
    deliver_summary("今天还差 2 件：写周报、交报销", None)
    assert popped == [("今天还差 2 件：写周报、交报销", SUMMARY_POPUP_TITLE)]
