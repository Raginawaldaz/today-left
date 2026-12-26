"""启动本机服务，并打开桌面窗口。"""

from __future__ import annotations

import ctypes
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Protocol

import uvicorn
import webview
from webview.window import Window

from app.due.popup import show_due_card
from app.due.reminder import acknowledge_reminder, collect_pending_reminders
from app.due.summary import acknowledge_summary, collect_pending_summary
from app.core.logging_setup import get_logger, is_debug, setup_logging
from app.core.main import app
from app.core.paths import icon_path
from app.core.remember_login import load_remembered_login
from app.pet.desktop import PetDesktop
from app.pet.window import (
    DUE_REMINDER_BUBBLE_S,
    PET_SIZE_MAX,
    PET_SIZE_MIN,
    pet_enabled,
    pet_size,
    set_pet_enabled,
    set_pet_size,
)
from app.core.tray import TrayIcon

WEEKLY_EXPORT_SUFFIX = ".txt"
WINDOWS_PLATFORM = "win32"
APP_USER_MODEL_ID = "today-left"
APP_USER_MODEL_ID_OK = 0
REMINDER_POLL_S = 15.0
SUMMARY_POPUP_TITLE = "今日汇总"


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_until_ready(port: int, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("本地服务启动超时")


def start_server(port: int) -> uvicorn.Server:
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="debug" if is_debug() else "warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="today-left-server", daemon=True)
    thread.start()
    wait_until_ready(port)
    return server


def is_safe_weekly_export_filename(filename: object) -> bool:
    """判断导出文件名是否为不含路径的 txt 基名。"""
    if not isinstance(filename, str) or not filename:
        return False
    path = Path(filename)
    if path.name != filename:
        return False
    if path.suffix.lower() != WEEKLY_EXPORT_SUFFIX:
        return False
    return bool(path.stem)


def write_weekly_report_file(directory: str | Path, filename: str, text: str) -> Path:
    """把周报纯文本写入用户选定目录，同名文件直接覆盖。"""
    if not is_safe_weekly_export_filename(filename):
        raise ValueError("导出文件名无效")
    if not isinstance(text, str):
        raise TypeError("导出内容无效")
    folder = Path(directory).resolve()
    if not folder.is_dir():
        raise FileNotFoundError("导出目录不存在")
    target = (folder / filename).resolve()
    if target.parent != folder:
        raise ValueError("导出文件名无效")
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return target


def _choose_directory() -> str | None:
    """弹出系统目录选择框；取消时返回 None。"""
    if not webview.windows:
        raise RuntimeError("桌面窗口未就绪")
    selected = webview.windows[0].create_file_dialog(webview.FileDialog.FOLDER)
    if not selected:
        return None
    return str(selected[0])


def _choose_files() -> list[str] | None:
    """弹出系统文件选择框，可多选；取消时返回 None。"""
    if not webview.windows:
        raise RuntimeError("桌面窗口未就绪")
    selected = webview.windows[0].create_file_dialog(
        webview.FileDialog.OPEN, allow_multiple=True
    )
    if not selected:
        return None
    return [str(item) for item in selected]


def _choose_export_directory() -> str | None:
    """兼容旧调用：选择周报导出目录。"""
    return _choose_directory()


class DesktopApi:
    """供前端调用的桌面窗口接口。"""

    def __init__(self, pet: PetDesktop | None = None) -> None:
        self._pet = pet

    def bind_pet(self, pet: PetDesktop | None) -> None:
        """窗口创建后再挂上桌宠编排对象。"""
        self._pet = pet

    def set_pet_enabled(self, enabled: bool) -> dict[str, bool]:
        """保存并立刻应用是否打开桌宠。

        Args:
            enabled: True 打开小羊，False 收起小羊。

        Returns:
            成功时 ok 为 True，并带回当前开关。
        """
        if not isinstance(enabled, bool):
            return {"ok": False, "pet_enabled": pet_enabled()}
        try:
            current = set_pet_enabled(enabled)
            pet = self._pet
            if pet is not None:
                pet.sync_enabled()
        except Exception:
            get_logger().exception("desktop_pet_enabled_failed")
            return {"ok": False, "pet_enabled": pet_enabled()}
        return {"ok": True, "pet_enabled": current}

    def set_pet_size(self, size: object) -> dict[str, bool | int]:
        """保存并立刻应用桌宠大小。

        Args:
            size: 桌宠边长，须为允许范围内的整数。

        Returns:
            成功时 ok 为 True，并带回当前大小。
        """
        if isinstance(size, bool) or not isinstance(size, (int, float)):
            return {"ok": False, "pet_size": pet_size()}
        if isinstance(size, float):
            if not size.is_integer():
                return {"ok": False, "pet_size": pet_size()}
            size = int(size)
        if size < PET_SIZE_MIN or size > PET_SIZE_MAX:
            return {"ok": False, "pet_size": pet_size()}
        try:
            current = set_pet_size(size)
            pet = self._pet
            if pet is not None:
                pet.apply_size()
        except Exception:
            get_logger().exception("desktop_pet_size_failed")
            return {"ok": False, "pet_size": pet_size()}
        return {"ok": True, "pet_size": current}

    def recenter_pet(self) -> dict[str, bool]:
        """把桌宠移回屏幕正中间。

        Returns:
            成功时 ok 为 True；桌宠未打开或移动失败时 ok 为 False。
        """
        pet = self._pet
        if pet is None:
            return {"ok": False}
        try:
            return {"ok": bool(pet.recenter())}
        except Exception:
            get_logger().exception("desktop_pet_recenter_failed")
            return {"ok": False}

    def export_weekly_report(self, filename: str, text: str) -> dict[str, bool | str]:
        """选择目录并保存周报 txt。

        Args:
            filename: 不含路径的 txt 文件名。
            text: 周报纯文本。

        Returns:
            成功时带路径；取消时 cancelled 为 True；失败时仅 ok 为 False。
        """
        if not is_safe_weekly_export_filename(filename) or not isinstance(text, str):
            return {"ok": False}
        try:
            selected = _choose_export_directory()
        except Exception:
            get_logger().exception("weekly_export_dialog_failed")
            return {"ok": False}
        if selected is None:
            return {"ok": False, "cancelled": True}
        try:
            path = write_weekly_report_file(selected, filename, text)
        except (OSError, ValueError, TypeError):
            get_logger().exception("weekly_export_write_failed")
            return {"ok": False}
        return {"ok": True, "path": str(path)}

    def choose_git_repo_directory(self) -> dict[str, bool | str]:
        """选择要关联的本地文件夹。

        Returns:
            成功时带路径；取消时 cancelled 为 True；失败时仅 ok 为 False。
        """
        try:
            selected = _choose_directory()
        except Exception:
            get_logger().error("git_repo_dialog_failed")
            return {"ok": False}
        if selected is None:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "path": selected}

    def choose_task_files(self) -> dict[str, bool | list[str]]:
        """选择要关联到任务的文件，可多选。

        Returns:
            成功时带路径列表；取消时 cancelled 为 True；失败时仅 ok 为 False。
        """
        try:
            selected = _choose_files()
        except Exception:
            get_logger().error("task_file_dialog_failed")
            return {"ok": False}
        if selected is None:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "paths": selected}

    def remembered_login(self) -> dict[str, bool | str | None]:
        """读取已记住的登录凭据，供桌面登录页回填。

        Returns:
            已记住时带用户名和密码；没有或读取失败时 remembered 为 False。
        """
        empty = {"remembered": False, "username": None, "password": None}
        try:
            loaded = load_remembered_login()
        except Exception:
            get_logger().exception("remember_login_desktop_read_failed")
            return empty
        if loaded is None:
            return empty
        return {
            "remembered": True,
            "username": loaded["username"],
            "password": loaded["password"],
        }


class DesktopWindow(Protocol):
    """关闭到托盘时需要的窗口操作。"""

    def hide(self) -> None:
        """隐藏窗口。"""

    def show(self) -> None:
        """显示窗口。"""

    def restore(self) -> None:
        """从最小化恢复窗口。"""

    def evaluate_js(self, script: str) -> object:
        """在页面里执行脚本。"""

    def destroy(self) -> None:
        """销毁窗口。"""


class CloseToTraySession:
    """把窗口关闭改成隐藏；只有明确退出时才真正关闭。"""

    def __init__(self, window: DesktopWindow) -> None:
        self._window = window
        self._allow_exit = False
        self.tray_ready = False

    def handle_closing(self) -> bool | None:
        """处理关闭请求。返回 False 表示取消关闭。"""
        if self._allow_exit or not self.tray_ready:
            return None
        try:
            self._window.hide()
        except Exception:
            get_logger().exception("desktop_hide_failed")
            return None
        return False

    def show_window(self) -> None:
        """重新显示并恢复窗口。"""
        try:
            self._window.show()
            self._window.restore()
        except Exception:
            get_logger().exception("desktop_show_failed")

    def run_script(self, script: str) -> bool:
        """在主窗口页面执行脚本。须在后台线程调用，界面线程调用会卡住。"""
        evaluate = getattr(self._window, "evaluate_js", None)
        if not callable(evaluate):
            return False
        try:
            evaluate(script)
        except Exception:
            get_logger().exception("desktop_script_failed")
            return False
        return True

    def quit_app(self) -> None:
        """允许退出并销毁窗口。"""
        self._allow_exit = True
        try:
            self._window.destroy()
        except Exception:
            self._allow_exit = False
            get_logger().exception("desktop_quit_failed")


def show_due_popup(message: str, title: str = "") -> None:
    """在 Windows 上弹出右下角大卡片提醒，关掉后才返回。"""
    if sys.platform != WINDOWS_PLATFORM:
        return
    text = str(message or "").strip()
    if not text:
        return
    if title:
        _invoke_on_ui(lambda: show_due_card(text, title))
        return
    _invoke_on_ui(lambda: show_due_card(text))


def _invoke_on_ui(action: object) -> None:
    try:
        from webview.platforms.winforms import BrowserView
    except ImportError:
        if callable(action):
            action()
        return
    if not BrowserView.instances:
        if callable(action):
            action()
        return
    form = next(iter(BrowserView.instances.values()))
    if form is None or not form.InvokeRequired:
        if callable(action):
            action()
        return
    from System import Action

    form.Invoke(Action(action))


def deliver_due_reminder(message: str, pet: PetDesktop | None) -> None:
    """桌宠可见时让小羊发言，否则弹窗。"""
    if pet is not None and pet.speak_due_reminder(message):
        time.sleep(DUE_REMINDER_BUBBLE_S)
        return
    show_due_popup(message)


def deliver_summary(message: str, pet: PetDesktop | None) -> None:
    """汇总提醒：桌宠可见时让小羊发言，否则弹“今日汇总”卡片。"""
    if pet is not None and pet.speak_due_reminder(message):
        time.sleep(DUE_REMINDER_BUBBLE_S)
        return
    show_due_popup(message, SUMMARY_POPUP_TITLE)


class DueReminderWatcher:
    """桌面进程里轮询截止提醒，并按桌宠显隐选择发言或弹窗。"""

    def __init__(self, pet: PetDesktop | None) -> None:
        self._pet = pet
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if sys.platform != WINDOWS_PLATFORM:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="today-left-due-reminder",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def tick(self) -> None:
        """检查并依次发出当前待提醒事项。"""
        pending = collect_pending_reminders()
        for item in pending:
            if self._stop.is_set():
                return
            try:
                deliver_due_reminder(item.message, self._pet)
                acknowledge_reminder(item.task_id, item.slot)
            except Exception:
                get_logger().exception("due_reminder_deliver_failed")
        self._tick_summary()

    def _tick_summary(self) -> None:
        """到了汇总时段且尚未提醒时，发出一次汇总。"""
        try:
            pending = collect_pending_summary()
            if pending is None or self._stop.is_set():
                return
            deliver_summary(pending.message, self._pet)
            acknowledge_summary(pending.key)
        except Exception:
            get_logger().exception("summary_reminder_failed")

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                get_logger().exception("due_reminder_tick_failed")
            if self._stop.wait(REMINDER_POLL_S):
                return


def bind_close_to_tray(
    window: Window,
    pet: PetDesktop | None = None,
    session: CloseToTraySession | None = None,
    watcher: DueReminderWatcher | None = None,
) -> CloseToTraySession:
    """拦截关闭并挂上托盘图标。"""
    active = session or CloseToTraySession(window)

    def quit_app() -> None:
        _stop_reminder_watcher(watcher)
        _shutdown_pet(pet)
        active.quit_app()

    tray = TrayIcon(
        icon_path(),
        active.show_window,
        quit_app,
        on_toggle_pet=None if pet is None else pet.toggle_pet,
        pet_hidden=None if pet is None else pet.pet_hidden,
        pet_enabled=None if pet is None else pet.pet_enabled,
    )
    if pet is not None:
        pet.bind_tray(tray)
        pet.bind_quit(quit_app)

    def on_before_show() -> None:
        try:
            tray.start()
        except Exception:
            get_logger().exception("desktop_tray_start_failed")
            active.tray_ready = False
        else:
            active.tray_ready = tray.is_running

    def on_shown() -> None:
        if pet is not None:
            pet.start()
        if watcher is not None:
            watcher.start()

    def on_closing() -> bool | None:
        result = active.handle_closing()
        if result is False:
            return False
        _stop_reminder_watcher(watcher)
        _shutdown_pet(pet)
        _stop_tray(tray)
        return result

    def on_closed() -> None:
        _stop_reminder_watcher(watcher)
        _shutdown_pet(pet)
        _stop_tray(tray)

    window.events.before_show += on_before_show
    window.events.shown += on_shown
    window.events.closing += on_closing
    window.events.closed += on_closed
    return active


def _stop_reminder_watcher(watcher: DueReminderWatcher | None) -> None:
    if watcher is None:
        return
    watcher.stop()


def _shutdown_pet(pet: PetDesktop | None) -> None:
    if pet is None:
        return
    pet.stop()
    pet.destroy_card()


def _stop_tray(tray: TrayIcon) -> None:
    try:
        tray.stop()
    except Exception:
        get_logger().exception("desktop_tray_stop_failed")


def set_windows_app_user_model_id() -> None:
    """让 Windows 任务栏使用本应用图标，而不是 python.exe。"""
    if sys.platform != WINDOWS_PLATFORM:
        return
    try:
        result = int(
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                APP_USER_MODEL_ID
            )
        )
    except (AttributeError, OSError, ValueError):
        get_logger().exception("desktop_app_id_failed")
        return
    if result != APP_USER_MODEL_ID_OK:
        get_logger().error("desktop_app_id_failed hr=%s", result)


def run_desktop(port: int = 0, debug: bool = False) -> None:
    setup_logging(debug=debug)
    set_windows_app_user_model_id()
    chosen = port or find_free_port()
    server = start_server(chosen)
    pet: PetDesktop | None = None
    watcher: DueReminderWatcher | None = None
    try:
        api = DesktopApi()
        window = webview.create_window(
            "today-left",
            f"http://127.0.0.1:{chosen}/",
            js_api=api,
            width=1180,
            height=780,
        )
        if window is None:
            raise RuntimeError("桌面窗口创建失败")
        session = CloseToTraySession(window)
        if sys.platform == WINDOWS_PLATFORM:
            pet = PetDesktop(chosen, session)
            pet.create_card_window()
            api.bind_pet(pet)
        watcher = DueReminderWatcher(pet) if sys.platform == WINDOWS_PLATFORM else None
        bind_close_to_tray(window, pet, session, watcher)
        _start_webview()
    except Exception:
        get_logger().exception("desktop_window_failed")
        raise
    finally:
        _stop_reminder_watcher(watcher)
        _shutdown_pet(pet)
        server.should_exit = True


def _start_webview() -> None:
    icon = icon_path()
    if icon.is_file():
        webview.start(icon=str(icon.resolve()))
        return
    get_logger().error("desktop_icon_missing path=%s", icon)
    webview.start()
