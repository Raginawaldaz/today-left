"""关闭到托盘与托盘打开、退出行为。"""

from __future__ import annotations

import struct
from pathlib import Path

from app.core.desktop import CloseToTraySession
from app.core.paths import icon_path

ICO_HEADER = b"\x00\x00\x01\x00"
ICO_DIR_ENTRY_SIZE = 16
ICO_MIN_SIZES = {16, 256}
ICO_LARGE_SIZE = 256
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
BMP_INFO_HEADER_SIZE = 40
ICO_BMP_BIT_COUNT = 32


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


def _ico_entries(data: bytes) -> list[tuple[int, bytes]]:
    reserved, image_type, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0
    assert image_type == 1
    entries: list[tuple[int, bytes]] = []
    offset = 6
    for _ in range(count):
        width, _height, _colors, _reserved, _planes, _bits, size, img_off = struct.unpack_from(
            "<BBBBHHII", data, offset
        )
        entries.append((ICO_LARGE_SIZE if width == 0 else width, data[img_off : img_off + size]))
        offset += ICO_DIR_ENTRY_SIZE
    return entries


def _ico_sizes(data: bytes) -> set[int]:
    return {width for width, _payload in _ico_entries(data)}


def test_icon_path_points_to_brand_ico() -> None:
    path = icon_path()
    assert path.name == "icon.ico"
    assert path.is_file()
    data = path.read_bytes()
    assert data[:4] == ICO_HEADER
    assert path == Path(__file__).resolve().parent.parent / "app" / "icon.ico"
    assert ICO_MIN_SIZES <= _ico_sizes(data)


def test_icon_small_frames_use_bmp() -> None:
    entries = _ico_entries(icon_path().read_bytes())
    assert entries
    for width, payload in entries:
        if width == ICO_LARGE_SIZE:
            assert payload[:8] == PNG_SIGNATURE
            continue
        assert payload[:8] != PNG_SIGNATURE
        header_size = struct.unpack_from("<I", payload, 0)[0]
        bit_count = struct.unpack_from("<H", payload, 14)[0]
        assert header_size == BMP_INFO_HEADER_SIZE
        assert bit_count == ICO_BMP_BIT_COUNT
