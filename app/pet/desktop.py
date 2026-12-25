"""桌面进程里的小羊与今日卡片编排：创建、显隐、定位和退出清理。"""

from __future__ import annotations

import json
import sys
import threading
from typing import Any

from app.agent.job import cancel_job
from app.agent.textgen import cancel_text_jobs
from app.core.logging_setup import get_logger
from app.core.session import is_logged_in
from app.pet.card import PetCardApi
from app.pet.drop import DropPayload, build_drop_payload
from app.pet.service import pet_public_snapshot
from app.pet.window import (
    WindowsPet,
    clamp_origin,
    pet_enabled,
    pet_size,
    window_size_for,
)

WINDOWS_PLATFORM = "win32"
CARD_WIDTH = 360
CARD_HEIGHT = 680
CARD_GAP = 8
CARD_TITLE = "today-left-pet-card"
DROP_LOGIN_HINT = "请先登录"
DROP_PAGE_FAILED = "主窗口没有响应，请稍后再拖一次"


def drop_script(payload: DropPayload) -> str:
    """生成把拖入内容交给主窗口页面的脚本。"""
    encoded = json.dumps(payload.to_dict(), ensure_ascii=False)
    return f"window.todayLeftReceiveDrop && window.todayLeftReceiveDrop({encoded})"


class PetDesktop:
    """把 Windows 小羊、今日卡片和主窗口绑在同一桌面进程里。"""

    def __init__(self, port: int, main_session: Any) -> None:
        self._port = port
        self._main_session = main_session
        self._card: Any = None
        self._pet: WindowsPet | None = None
        self._card_open = False
        self._tray: Any = None
        self._quit = main_session.quit_app
        self._allow_card_close = False

    def bind_tray(self, tray: Any) -> None:
        self._tray = tray

    def bind_quit(self, quit_app: object) -> None:
        if callable(quit_app):
            self._quit = quit_app

    def create_card_window(self) -> Any:
        """在 webview.start() 之前隐藏创建卡片窗口，避免登录后被清掉 Cookie。"""
        import webview

        api = PetCardApi(
            self.show_main,
            self.hide_card,
            self.refresh_pet,
            on_choose_workdir=self.choose_workdir,
        )
        window = webview.create_window(
            CARD_TITLE,
            f"http://127.0.0.1:{self._port}/static/pet/card.html",
            js_api=api,
            width=CARD_WIDTH,
            height=CARD_HEIGHT,
            hidden=True,
            frameless=True,
            easy_drag=False,
            text_select=True,
            on_top=True,
            resizable=False,
            shadow=True,
        )
        if window is None:
            raise RuntimeError("桌宠卡片窗口创建失败")
        window.events.closing += self._on_card_closing
        self._card = window
        return window

    def start(self) -> None:
        """主窗口显示后启动小羊。关闭桌宠或失败时不创建窗口。"""
        if sys.platform != WINDOWS_PLATFORM:
            return
        if not pet_enabled():
            return
        if self._pet is not None:
            return
        try:
            pet = WindowsPet(
                on_toggle_card=self.toggle_card,
                on_open_main=self.show_main,
                on_hide=self.hide_pet,
                on_quit=self._quit,
                load_snapshot=pet_public_snapshot,
                on_drop=self.handle_drop,
            )
            pet.start()
            self._pet = pet
        except Exception:
            get_logger().exception("pet_start_failed")
            self._pet = None

    def handle_drop(self, text: str, paths: list[str]) -> None:
        """收到拖到小羊身上的内容后，在后台线程整理并交给主窗口。"""
        worker = threading.Thread(
            target=self._deliver_drop,
            args=(str(text or ""), [str(item) for item in paths or []]),
            name="today-left-pet-drop",
            daemon=True,
        )
        worker.start()

    def _deliver_drop(self, text: str, paths: list[str]) -> None:
        try:
            if not is_logged_in():
                self._pet_say(DROP_LOGIN_HINT)
                return
            payload = build_drop_payload(text, paths)
            for note in payload.notes:
                self._pet_say(note)
            if not payload.usable:
                return
            self.show_main()
            if not self._run_main_script(drop_script(payload)):
                self._pet_say(DROP_PAGE_FAILED)
        except Exception:
            get_logger().exception("pet_drop_deliver_failed")

    def _run_main_script(self, script: str) -> bool:
        runner = getattr(self._main_session, "run_script", None)
        if not callable(runner):
            return False
        return bool(runner(script))

    def _pet_say(self, text: str) -> None:
        pet = self._pet
        say = getattr(pet, "say", None)
        if callable(say):
            say(text)

    def choose_workdir(self) -> dict[str, Any]:
        """弹出系统目录选择框，供桌宠派发 Agent 使用。"""
        from app.core.desktop import _choose_directory

        try:
            selected = _choose_directory()
        except Exception:
            get_logger().exception("pet_workdir_dialog_failed")
            return {"ok": False, "detail": "无法选择目录"}
        if selected is None:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "path": selected}

    def stop(self) -> None:
        """退出前收起卡片并关掉小羊窗口。"""
        cancel_job()
        cancel_text_jobs()
        self.hide_card()
        pet = self._pet
        self._pet = None
        if pet is None:
            return
        try:
            pet.stop()
        except Exception:
            get_logger().exception("pet_stop_failed")

    def destroy_card(self) -> None:
        """真正销毁卡片窗口，让进程可以结束。"""
        card = self._card
        self._card = None
        self._card_open = False
        self._allow_card_close = True
        if card is None:
            return
        try:
            card.destroy()
        except Exception:
            get_logger().exception("pet_card_destroy_failed")

    def toggle_card(self) -> None:
        if self._card_open:
            self.hide_card()
            return
        self.show_card()

    def show_card(self) -> None:
        card = self._card
        if card is None:
            return
        if not self._card_ready():
            return
        try:
            self._place_card()
            card.show()
            self._card_open = True
            self._notify_pet_card(True)
        except Exception:
            get_logger().exception("pet_card_show_failed")

    def hide_card(self) -> None:
        card = self._card
        self._card_open = False
        self._notify_pet_card(False)
        if card is None:
            return
        if not self._card_ready():
            return
        try:
            card.hide()
        except Exception:
            get_logger().exception("pet_card_hide_failed")

    def _card_ready(self) -> bool:
        """卡片窗口是否已完成首次显示；未就绪时 hide/show/move 会阻塞等待。"""
        card = self._card
        if card is None:
            return False
        shown = getattr(getattr(card, "events", None), "shown", None)
        is_set = getattr(shown, "is_set", None)
        if not callable(is_set):
            return False
        return bool(is_set())

    def show_main(self) -> None:
        self._main_session.show_window()

    def hide_pet(self) -> None:
        self.hide_card()
        pet = self._pet
        if pet is None:
            return
        pet.set_hidden(True)
        self._refresh_tray_menu()

    def toggle_pet(self) -> None:
        pet = self._pet
        if pet is None:
            return
        pet.toggle_hidden()
        if pet.is_hidden:
            self.hide_card()
        self._refresh_tray_menu()

    def pet_hidden(self) -> bool:
        pet = self._pet
        return True if pet is None else pet.is_hidden

    def pet_visible(self) -> bool:
        """小羊已启动且当前没有隐藏。"""
        pet = self._pet
        if pet is None or not pet_enabled():
            return False
        if not getattr(pet, "is_running", False):
            return False
        return not bool(pet.is_hidden)

    def speak_due_reminder(self, text: str) -> bool:
        """桌宠可见时让小羊说出截止提醒。"""
        if not self.pet_visible():
            return False
        pet = self._pet
        announce = getattr(pet, "announce_due", None)
        if not callable(announce):
            return False
        try:
            return bool(announce(text))
        except Exception:
            get_logger().exception("pet_due_announce_failed")
            return False

    def pet_enabled(self) -> bool:
        """设置或偏好里是否打开桌宠。"""
        return pet_enabled()

    def sync_enabled(self) -> None:
        """按当前偏好启动或收起小羊，并刷新托盘菜单。"""
        if pet_enabled():
            self.start()
        else:
            self.stop()
        self._refresh_tray_menu()

    def apply_size(self) -> None:
        """按已保存大小重绘小羊，并在卡片打开时重新贴边。"""
        pet = self._pet
        if pet is None:
            return
        setter = getattr(pet, "set_size", None)
        if callable(setter):
            setter(pet_size())
        if self._card_open and self._card_ready():
            try:
                self._place_card()
            except Exception:
                get_logger().exception("pet_card_place_failed")

    def recenter(self) -> bool:
        """收起卡片并把小羊移回屏幕中间；未打开时返回 False。"""
        pet = self._pet
        if pet is None or not pet_enabled():
            return False
        was_hidden = pet.is_hidden
        self.hide_card()
        recenter = getattr(pet, "recenter", None)
        if not callable(recenter):
            return False
        try:
            moved = bool(recenter())
        except Exception:
            get_logger().exception("pet_recenter_failed")
            return False
        if moved and was_hidden:
            self._refresh_tray_menu()
        return moved

    def refresh_pet(self) -> None:
        pet = self._pet
        if pet is None:
            return
        pet.refresh()

    def _window_size(self) -> int:
        pet = self._pet
        size = getattr(pet, "window_size", None) if pet is not None else None
        if isinstance(size, int) and size > 0:
            return size
        return window_size_for(pet_size())

    def _place_card(self) -> None:
        card = self._card
        pet = self._pet
        if card is None:
            return
        if pet is None:
            return
        import webview

        screens = webview.screens
        screen = screens[0] if screens else None
        if screen is None:
            area = (0, 0, 1920, 1080)
        else:
            area = (
                int(screen.x),
                int(screen.y),
                int(screen.x + screen.width),
                int(screen.y + screen.height),
            )
        pet_x, pet_y = pet.origin()
        window = self._window_size()
        x = pet_x - CARD_WIDTH - CARD_GAP
        y = pet_y + window - CARD_HEIGHT
        if x < area[0] + CARD_GAP:
            x = pet_x + window + CARD_GAP
        x, y = clamp_origin(x, y, CARD_WIDTH, CARD_HEIGHT, area)
        card.move(x, y)

    def _on_card_closing(self) -> bool | None:
        if self._allow_card_close:
            return None
        self.hide_card()
        return False

    def _notify_pet_card(self, opened: bool) -> None:
        pet = self._pet
        if pet is None:
            return
        notify = getattr(pet, "set_card_open", None)
        if callable(notify):
            notify(opened)

    def _refresh_tray_menu(self) -> None:
        tray = self._tray
        if tray is None:
            return
        try:
            tray.refresh_pet_menu()
        except Exception:
            get_logger().exception("pet_tray_menu_failed")
