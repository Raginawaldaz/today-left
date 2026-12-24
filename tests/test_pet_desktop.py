"""桌宠编排：按开关启动或跳过小羊。"""

from __future__ import annotations

from app.pet_desktop import PetDesktop
from app.pet_window import save_pet_state


class FakeSession:
    """提供退出回调的假主窗口会话。"""

    def quit_app(self) -> None:
        return None

    def show_window(self) -> None:
        return None


class FakePet:
    """记录是否启动的假小羊。"""

    started = 0

    def __init__(self, **_kwargs: object) -> None:
        self.is_hidden = False

    def start(self) -> None:
        FakePet.started += 1

    def stop(self) -> None:
        return None


def test_pet_desktop_skips_start_when_disabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    monkeypatch.setattr("app.pet_desktop.sys.platform", "win32")
    monkeypatch.setattr("app.pet_desktop.WindowsPet", FakePet)
    FakePet.started = 0
    save_pet_state(hidden=False, x=None, y=None, enabled=False)
    desktop = PetDesktop(8000, FakeSession())
    desktop.start()
    assert FakePet.started == 0
    assert desktop._pet is None
    assert desktop.pet_enabled() is False


def test_pet_desktop_starts_when_enabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    monkeypatch.setattr("app.pet_desktop.sys.platform", "win32")
    monkeypatch.setattr("app.pet_desktop.WindowsPet", FakePet)
    FakePet.started = 0
    save_pet_state(hidden=False, x=None, y=None, enabled=True)
    desktop = PetDesktop(8000, FakeSession())
    desktop.start()
    assert FakePet.started == 1
    assert desktop._pet is not None
    desktop.sync_enabled()
    assert FakePet.started == 1
