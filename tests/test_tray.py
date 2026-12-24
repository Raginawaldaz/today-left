"""关闭到托盘与托盘打开、退出行为。"""

from __future__ import annotations

from pathlib import Path

from app.desktop import CloseToTraySession
from app.paths import icon_path


class FakeWindow:
    """记录窗口操作的假窗口。"""

    def __init__(self) -> None:
        self.hidden = False
        self.shown = False
        self.restored = False
        self.destroyed = False
        self.hide_error = False
        self.destroy_error = False

    def hide(self) -> None:
        if self.hide_error:
            raise RuntimeError("hide failed")
        self.hidden = True

    def show(self) -> None:
        self.shown = True

    def restore(self) -> None:
        self.restored = True

    def destroy(self) -> None:
        if self.destroy_error:
            raise RuntimeError("destroy failed")
        self.destroyed = True


def test_close_hides_window_when_tray_ready() -> None:
    window = FakeWindow()
    session = CloseToTraySession(window)
    session.tray_ready = True
    assert session.handle_closing() is False
    assert window.hidden is True
    assert window.destroyed is False


def test_close_allowed_when_tray_not_ready() -> None:
    window = FakeWindow()
    session = CloseToTraySession(window)
    assert session.handle_closing() is None
    assert window.hidden is False


def test_close_allowed_after_quit_requested() -> None:
    window = FakeWindow()
    session = CloseToTraySession(window)
    session.tray_ready = True
    session.quit_app()
    assert window.destroyed is True
    assert session.handle_closing() is None
    assert window.hidden is False


def test_close_allows_exit_when_hide_fails() -> None:
    window = FakeWindow()
    window.hide_error = True
    session = CloseToTraySession(window)
    session.tray_ready = True
    assert session.handle_closing() is None
    assert window.hidden is False


def test_tray_open_shows_and_restores_window() -> None:
    window = FakeWindow()
    session = CloseToTraySession(window)
    session.show_window()
    assert window.shown is True
    assert window.restored is True


def test_tray_quit_sets_exit_and_destroys_window() -> None:
    window = FakeWindow()
    session = CloseToTraySession(window)
    session.tray_ready = True
    session.quit_app()
    assert window.destroyed is True
    assert session.handle_closing() is None


def test_tray_quit_keeps_running_when_destroy_fails() -> None:
    window = FakeWindow()
    window.destroy_error = True
    session = CloseToTraySession(window)
    session.tray_ready = True
    session.quit_app()
    assert window.destroyed is False
    assert session.handle_closing() is False
    assert window.hidden is True


def test_icon_path_points_to_brand_ico() -> None:
    path = icon_path()
    assert path.name == "icon.ico"
    assert path.is_file()
    header = path.read_bytes()[:4]
    assert header == b"\x00\x00\x01\x00"
    assert path == Path(__file__).resolve().parent.parent / "app" / "icon.ico"
