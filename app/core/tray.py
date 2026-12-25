"""Windows 系统托盘图标：左键打开窗口，右键可打开或退出。"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.pet.profile import pet_text

TRAY_TOOLTIP = "today-left"
MENU_OPEN_TEXT = "打开"
MENU_QUIT_TEXT = "退出"
WINDOWS_PLATFORM = "win32"


class TrayIcon:
    """在系统托盘显示常驻图标，并把点击转给调用方。"""

    def __init__(
        self,
        icon_file: Path,
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
        on_toggle_pet: Callable[[], None] | None = None,
        pet_hidden: Callable[[], bool] | None = None,
        pet_enabled: Callable[[], bool] | None = None,
    ) -> None:
        self._icon_file = icon_file
        self._on_open = on_open
        self._on_quit = on_quit
        self._on_toggle_pet = on_toggle_pet
        self._pet_hidden = pet_hidden
        self._pet_enabled = pet_enabled
        # pythonnet 控件没有稳定的静态类型
        self._notify: Any = None
        self._menu: Any = None
        self._pet_item: Any = None

    @property
    def is_running(self) -> bool:
        """托盘图标是否已经显示。"""
        return self._notify is not None

    def start(self) -> None:
        """在 UI 线程创建并显示托盘图标。"""
        if sys.platform != WINDOWS_PLATFORM:
            raise RuntimeError("系统托盘仅支持 Windows")
        _invoke_on_ui(self._start_winforms)

    def stop(self) -> None:
        """隐藏并释放托盘图标。"""
        if self._notify is None:
            return
        _invoke_on_ui(self._stop_winforms)

    def _start_winforms(self) -> None:
        if self._notify is not None:
            return
        winforms, drawing = _load_winforms()
        notify = winforms.NotifyIcon()
        notify.Icon = _load_drawing_icon(drawing, self._icon_file)
        notify.Text = TRAY_TOOLTIP
        notify.Visible = True
        menu = winforms.ContextMenuStrip()
        open_item = winforms.ToolStripMenuItem(MENU_OPEN_TEXT)
        quit_item = winforms.ToolStripMenuItem(MENU_QUIT_TEXT)
        open_item.Click += self._handle_open
        quit_item.Click += self._handle_quit
        menu.Items.Add(open_item)
        if self._on_toggle_pet is not None:
            pet_item = winforms.ToolStripMenuItem(self._pet_menu_text())
            pet_item.Click += self._handle_toggle_pet
            enabled = True if self._pet_enabled is None else bool(self._pet_enabled())
            pet_item.Visible = enabled
            menu.Items.Add(pet_item)
            self._pet_item = pet_item
        menu.Items.Add(quit_item)
        menu.Opening += lambda _s, _e: self._refresh_pet_menu()
        notify.ContextMenuStrip = menu
        notify.MouseClick += self._handle_mouse_click
        self._notify = notify
        self._menu = menu

    def refresh_pet_menu(self) -> None:
        """按当前显隐状态更新托盘里的小羊菜单文字。"""
        if self._pet_item is None:
            return
        _invoke_on_ui(self._refresh_pet_menu)

    def _refresh_pet_menu(self) -> None:
        if self._pet_item is None:
            return
        enabled = True if self._pet_enabled is None else bool(self._pet_enabled())
        self._pet_item.Visible = enabled
        self._pet_item.Text = self._pet_menu_text()

    def _pet_menu_text(self) -> str:
        hidden = bool(self._pet_hidden()) if self._pet_hidden is not None else False
        labels = pet_text()
        return labels.show_label if hidden else labels.hide_label

    def _stop_winforms(self) -> None:
        notify = self._notify
        self._notify = None
        self._menu = None
        if notify is None:
            return
        notify.Visible = False
        notify.Dispose()

    def _handle_mouse_click(self, _sender: object, args: object) -> None:
        winforms, _drawing = _load_winforms()
        button = getattr(args, "Button", None)
        if button == winforms.MouseButtons.Left:
            self._handle_open(_sender, args)

    def _handle_open(self, _sender: object, _args: object) -> None:
        self._on_open()

    def _handle_quit(self, _sender: object, _args: object) -> None:
        self._on_quit()

    def _handle_toggle_pet(self, _sender: object, _args: object) -> None:
        if self._on_toggle_pet is None:
            return
        self._on_toggle_pet()
        self._refresh_pet_menu()


def _load_winforms() -> tuple[Any, Any]:
    """加载已随 pywebview 安装的 WinForms 与 Drawing。"""
    import clr

    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Drawing as drawing
    import System.Windows.Forms as winforms

    return winforms, drawing


def _load_drawing_icon(drawing: Any, icon_file: Path) -> Any:
    if icon_file.is_file():
        return drawing.Icon(str(icon_file))
    get_logger().error("desktop_icon_missing path=%s", icon_file)
    return drawing.SystemIcons.Application


def _browser_form() -> Any | None:
    try:
        from webview.platforms.winforms import BrowserView
    except ImportError:
        return None
    if not BrowserView.instances:
        return None
    return next(iter(BrowserView.instances.values()))


def _invoke_on_ui(action: Callable[[], None]) -> None:
    form = _browser_form()
    if form is None or not form.InvokeRequired:
        action()
        return
    from System import Action

    form.Invoke(Action(action))
