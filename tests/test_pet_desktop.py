"""桌宠编排：按开关启动或跳过小羊。"""

from __future__ import annotations

from types import SimpleNamespace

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
    hidden = False
    recenter_calls = 0

    def __init__(self, **_kwargs: object) -> None:
        self.is_hidden = FakePet.hidden

    def start(self) -> None:
        FakePet.started += 1

    def stop(self) -> None:
        return None

    def recenter(self) -> bool:
        FakePet.recenter_calls += 1
        self.is_hidden = False
        return True


class FakeShown:
    """模拟 pywebview 窗口的 shown 事件。"""

    def __init__(self, ready: bool) -> None:
        self._ready = ready

    def is_set(self) -> bool:
        return self._ready


class FakeCard:
    """记录 show/hide 调用次数的假卡片窗口。"""

    def __init__(self, *, shown: bool) -> None:
        self.show_calls = 0
        self.hide_calls = 0
        self.move_calls = 0
        self.events = SimpleNamespace(shown=FakeShown(shown))

    def show(self) -> None:
        self.show_calls += 1

    def hide(self) -> None:
        self.hide_calls += 1

    def move(self, _x: int, _y: int) -> None:
        self.move_calls += 1


def test_pet_desktop_skips_start_when_disabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    monkeypatch.setattr("app.pet_desktop.sys.platform", "win32")
    monkeypatch.setattr("app.pet_desktop.WindowsPet", FakePet)
    FakePet.started = 0
    FakePet.hidden = False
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
    FakePet.hidden = False
    save_pet_state(hidden=False, x=None, y=None, enabled=True)
    desktop = PetDesktop(8000, FakeSession())
    desktop.start()
    assert FakePet.started == 1
    assert desktop._pet is not None
    desktop.sync_enabled()
    assert FakePet.started == 1


def test_pet_desktop_does_not_hide_card_when_pet_already_hidden(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    monkeypatch.setattr("app.pet_desktop.sys.platform", "win32")
    monkeypatch.setattr("app.pet_desktop.WindowsPet", FakePet)
    FakePet.started = 0
    FakePet.hidden = True
    save_pet_state(hidden=True, x=None, y=None, enabled=True)
    desktop = PetDesktop(8000, FakeSession())
    card = FakeCard(shown=False)
    desktop._card = card
    try:
        desktop.start()
        assert FakePet.started == 1
        assert desktop._pet is not None
        assert desktop._pet.is_hidden is True
        assert card.hide_calls == 0
    finally:
        FakePet.hidden = False


def test_pet_desktop_recenter_skips_when_closed(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    monkeypatch.setattr("app.pet_desktop.sys.platform", "win32")
    monkeypatch.setattr("app.pet_desktop.WindowsPet", FakePet)
    save_pet_state(hidden=False, x=None, y=None, enabled=False)
    desktop = PetDesktop(8000, FakeSession())
    assert desktop.recenter() is False


def test_pet_desktop_recenter_hides_card_and_moves_pet(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    monkeypatch.setattr("app.pet_desktop.sys.platform", "win32")
    monkeypatch.setattr("app.pet_desktop.WindowsPet", FakePet)
    FakePet.started = 0
    FakePet.hidden = False
    FakePet.recenter_calls = 0
    save_pet_state(hidden=False, x=None, y=None, enabled=True)
    desktop = PetDesktop(8000, FakeSession())
    card = FakeCard(shown=True)
    desktop._card = card
    desktop._card_open = True
    try:
        desktop.start()
        assert desktop.recenter() is True
        assert FakePet.recenter_calls == 1
        assert card.hide_calls == 1
        assert desktop._card_open is False
    finally:
        FakePet.hidden = False


def test_card_show_and_hide_skip_until_window_shown() -> None:
    desktop = PetDesktop(8000, FakeSession())
    card = FakeCard(shown=False)
    desktop._card = card
    desktop._card_open = True
    desktop.hide_card()
    desktop.show_card()
    assert card.hide_calls == 0
    assert card.show_calls == 0
    assert card.move_calls == 0
    assert desktop._card_open is False
