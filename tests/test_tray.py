"""关闭到托盘与托盘打开、退出行为。"""

from __future__ import annotations

import struct
from pathlib import Path

from app.desktop import CloseToTraySession
from app.paths import icon_path

ICO_HEADER = b"\x00\x00\x01\x00"
ICO_DIR_ENTRY_SIZE = 16
ICO_MIN_SIZES = {16, 256}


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


def _ico_sizes(data: bytes) -> set[int]:
    reserved, image_type, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0
    assert image_type == 1
    sizes: set[int] = set()
    offset = 6
    for _ in range(count):
        width, height = struct.unpack_from("<BB", data, offset)
        sizes.add(256 if width == 0 else width)
        sizes.add(256 if height == 0 else height)
        offset += ICO_DIR_ENTRY_SIZE
    return sizes


def test_icon_path_points_to_brand_ico() -> None:
    path = icon_path()
    assert path.name == "icon.ico"
    assert path.is_file()
    data = path.read_bytes()
    assert data[:4] == ICO_HEADER
    assert path == Path(__file__).resolve().parent.parent / "app" / "icon.ico"
    assert ICO_MIN_SIZES <= _ico_sizes(data)
