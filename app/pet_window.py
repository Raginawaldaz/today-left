"""Windows 透明小羊窗口：按任务状态换表情，并显示可穿透的状态气泡。"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.logging_setup import get_logger
from app.paths import data_dir, pet_state_path, static_dir

WINDOWS_PLATFORM = "win32"
PET_SIZE = 84
PET_PAD = 8
PET_WINDOW_SIZE = PET_SIZE + PET_PAD * 2
BUBBLE_WIDTH = 220
BUBBLE_HEIGHT = 36
SCREEN_MARGIN = 16
DRAG_THRESHOLD = 4
REFRESH_MS = 1500
HAPPY_HOLD_MS = 1800
ALPHA_HIT_MIN = 16
SPRITE_IDLE = "sheep_idle"
SPRITE_HAPPY = "sheep_happy"
SPRITE_URGENT = "sheep_urgent"
SPRITE_DRAFT = "sheep_draft"
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
DIB_RGB_COLORS = 0
BI_RGB = 0
LOGGED_OUT_BUBBLE = "请先登录"


def sprite_dir() -> Path:
    """返回桌宠图片目录。"""
    return static_dir() / "pet"


def bubble_text(snapshot: dict[str, Any]) -> str | None:
    """根据快照生成气泡文案；无需提示时返回 None。"""
    if not snapshot.get("logged_in"):
        return str(snapshot.get("detail") or LOGGED_OUT_BUBBLE)
    counts = snapshot.get("counts") or {}
    overdue = int(counts.get("overdue") or 0)
    remaining = int(counts.get("remaining") or 0)
    if overdue > 0:
        return f"逾期 {overdue} 件啦!"
    if remaining > 0:
        return f"还差 {remaining} 件"
    return None


def sprite_name(snapshot: dict[str, Any], *, happy: bool = False) -> str:
    """按登录状态和今日进度选择小羊表情文件名（不含扩展名）。"""
    if happy:
        return SPRITE_HAPPY
    if not snapshot.get("logged_in"):
        return SPRITE_IDLE
    counts = snapshot.get("counts") or {}
    if int(counts.get("overdue") or 0) > 0:
        return SPRITE_URGENT
    remaining = int(counts.get("remaining") or 0)
    done_today = int(counts.get("done_today") or 0)
    if remaining == 0 and done_today > 0:
        return SPRITE_HAPPY
    if int(counts.get("drafts") or 0) > 0:
        return SPRITE_DRAFT
    return SPRITE_IDLE


def clamp_origin(x: int, y: int, width: int, height: int, area: tuple[int, int, int, int]) -> tuple[int, int]:
    """把窗口左上角限制在屏幕工作区内。"""
    left, top, right, bottom = area
    max_x = max(left, right - width)
    max_y = max(top, bottom - height)
    return min(max(x, left), max_x), min(max(y, top), max_y)


def _default_pet_state() -> dict[str, Any]:
    return {"hidden": False, "x": None, "y": None, "enabled": True}


def load_pet_state() -> dict[str, Any]:
    """读取桌宠位置、显隐和是否启用；文件缺失或损坏时返回默认值。"""
    path = pet_state_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_pet_state()
    if not isinstance(payload, dict):
        return _default_pet_state()
    x = payload.get("x")
    y = payload.get("y")
    enabled = payload.get("enabled")
    return {
        "hidden": bool(payload.get("hidden")),
        "x": int(x) if isinstance(x, int) else None,
        "y": int(y) if isinstance(y, int) else None,
        "enabled": True if enabled is None else bool(enabled),
    }


def save_pet_state(
    *,
    hidden: bool,
    x: int | None,
    y: int | None,
    enabled: bool | None = None,
) -> None:
    """把桌宠位置、显隐和启用状态写入 data/pet.json。"""
    current = load_pet_state()
    payload = {
        "hidden": bool(hidden),
        "x": x,
        "y": y,
        "enabled": current["enabled"] if enabled is None else bool(enabled),
    }
    path = pet_state_path()
    try:
        data_dir()
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        get_logger().exception("pet_state_write_failed")


def pet_enabled() -> bool:
    """当前是否打开桌宠。"""
    return bool(load_pet_state()["enabled"])


def set_pet_enabled(enabled: bool) -> bool:
    """保存是否打开桌宠，并保留已有位置与显隐。"""
    state = load_pet_state()
    save_pet_state(
        hidden=bool(state["hidden"]),
        x=state["x"],
        y=state["y"],
        enabled=bool(enabled),
    )
    return pet_enabled()


class WindowsPet:
    """在桌面上显示可拖动的透明小羊，并把点击交给调用方。"""

    def __init__(
        self,
        on_toggle_card: Callable[[], None],
        on_open_main: Callable[[], None],
        on_hide: Callable[[], None],
        on_quit: Callable[[], None],
        load_snapshot: Callable[[], dict[str, Any]],
    ) -> None:
        self._on_toggle_card = on_toggle_card
        self._on_open_main = on_open_main
        self._on_hide = on_hide
        self._on_quit = on_quit
        self._load_snapshot = load_snapshot
        self._pet_form: Any = None
        self._bubble_form: Any = None
        self._timer: Any = None
        self._happy_timer: Any = None
        self._sprites: dict[str, Any] = {}
        self._hidden = False
        self._happy = False
        self._dragging = False
        self._moved = False
        self._drag_origin = (0, 0)
        self._press_screen = (0, 0)
        self._last_done = 0
        self._bitmap: Any = None
        self._bubble_bitmap: Any = None

    @property
    def is_running(self) -> bool:
        return self._pet_form is not None

    @property
    def is_hidden(self) -> bool:
        return self._hidden

    def origin(self) -> tuple[int, int]:
        form = self._pet_form
        if form is None:
            return (0, 0)
        return int(form.Left), int(form.Top)

    def start(self) -> None:
        """在 UI 线程创建小羊和气泡窗口。"""
        if sys.platform != WINDOWS_PLATFORM:
            raise RuntimeError("桌面小羊仅支持 Windows")
        _invoke_on_ui(self._start_winforms)

    def stop(self) -> None:
        """关闭小羊、气泡和刷新定时器。"""
        if self._pet_form is None and self._bubble_form is None:
            return
        _invoke_on_ui(self._stop_winforms)

    def set_hidden(self, hidden: bool) -> None:
        """显示或隐藏小羊，并保存显隐状态。"""
        _invoke_on_ui(lambda: self._apply_hidden(hidden))

    def toggle_hidden(self) -> None:
        self.set_hidden(not self._hidden)

    def refresh(self) -> None:
        """立刻按当前清单刷新表情和气泡。"""
        if not self.is_running:
            return
        _invoke_on_ui(self._refresh_winforms)

    def _start_winforms(self) -> None:
        if self._pet_form is not None:
            return
        winforms, drawing = _load_winforms()
        self._load_sprites(drawing)
        state = load_pet_state()
        self._hidden = bool(state["hidden"])
        area = _work_area(winforms)
        default_x = area[2] - PET_WINDOW_SIZE - SCREEN_MARGIN
        default_y = area[3] - PET_WINDOW_SIZE - SCREEN_MARGIN
        x = default_x if state["x"] is None else int(state["x"])
        y = default_y if state["y"] is None else int(state["y"])
        x, y = clamp_origin(x, y, PET_WINDOW_SIZE, PET_WINDOW_SIZE, area)
        self._bubble_form = self._build_bubble_form(winforms)
        self._pet_form = self._build_pet_form(winforms, x, y)
        self._timer = winforms.Timer()
        self._timer.Interval = REFRESH_MS
        self._timer.Tick += self._on_tick
        self._timer.Start()
        self._apply_hidden(self._hidden)
        self._refresh_winforms()

    def _stop_winforms(self) -> None:
        self._persist_state()
        self._stop_timer(self._timer)
        self._stop_timer(self._happy_timer)
        self._timer = None
        self._happy_timer = None
        self._close_form(self._bubble_form)
        self._close_form(self._pet_form)
        self._bubble_form = None
        self._pet_form = None
        self._dispose_bitmap("_bitmap")
        self._dispose_bitmap("_bubble_bitmap")
        for bitmap in self._sprites.values():
            try:
                bitmap.Dispose()
            except Exception:
                get_logger().exception("pet_sprite_dispose_failed")
        self._sprites = {}

    def _apply_hidden(self, hidden: bool) -> None:
        self._hidden = bool(hidden)
        pet = self._pet_form
        bubble = self._bubble_form
        if pet is None:
            return
        if self._hidden:
            pet.Hide()
            if bubble is not None:
                bubble.Hide()
        else:
            pet.Show()
            if self._bitmap is not None:
                _update_layered(pet, self._bitmap)
            self._sync_bubble()
        self._persist_state()

    def _refresh_winforms(self) -> None:
        if self._pet_form is None:
            return
        snapshot = self._load_snapshot()
        done_today = int((snapshot.get("counts") or {}).get("done_today") or 0)
        if snapshot.get("logged_in") and done_today > self._last_done:
            self._flash_happy()
        if snapshot.get("logged_in"):
            self._last_done = done_today
        self._paint_pet(sprite_name(snapshot, happy=self._happy))
        self._paint_bubble(bubble_text(snapshot))
        self._sync_bubble()

    def _flash_happy(self) -> None:
        winforms, _drawing = _load_winforms()
        self._happy = True
        self._stop_timer(self._happy_timer)
        timer = winforms.Timer()
        timer.Interval = HAPPY_HOLD_MS

        def on_tick(_sender: object, _args: object) -> None:
            self._happy = False
            self._stop_timer(timer)
            self._happy_timer = None
            self._refresh_winforms()

        timer.Tick += on_tick
        timer.Start()
        self._happy_timer = timer

    def _build_pet_form(self, winforms: Any, x: int, y: int) -> Any:
        form = _layered_form(winforms)
        form.Width = PET_WINDOW_SIZE
        form.Height = PET_WINDOW_SIZE
        form.Left = x
        form.Top = y
        form.MouseDown += self._on_mouse_down
        form.MouseMove += self._on_mouse_move
        form.MouseUp += self._on_mouse_up
        menu = winforms.ContextMenuStrip()
        open_item = winforms.ToolStripMenuItem("打开主窗口")
        hide_item = winforms.ToolStripMenuItem("隐藏小羊")
        quit_item = winforms.ToolStripMenuItem("退出")
        open_item.Click += lambda _s, _e: self._on_open_main()
        hide_item.Click += lambda _s, _e: self._on_hide()
        quit_item.Click += lambda _s, _e: self._on_quit()
        menu.Items.Add(open_item)
        menu.Items.Add(hide_item)
        menu.Items.Add(quit_item)
        form.ContextMenuStrip = menu
        form.Show()
        _apply_layered_style(form, click_through=False)
        return form

    def _build_bubble_form(self, winforms: Any) -> Any:
        form = _layered_form(winforms)
        form.Width = BUBBLE_WIDTH
        form.Height = BUBBLE_HEIGHT
        form.Show()
        _apply_layered_style(form, click_through=True)
        return form

    def _on_mouse_down(self, _sender: object, args: object) -> None:
        winforms, _drawing = _load_winforms()
        if getattr(args, "Button", None) != winforms.MouseButtons.Left:
            return
        form = self._pet_form
        self._dragging = True
        self._moved = False
        self._drag_origin = (int(args.X), int(args.Y))
        self._press_screen = (int(form.Left) + int(args.X), int(form.Top) + int(args.Y))

    def _on_mouse_move(self, _sender: object, args: object) -> None:
        if not self._dragging:
            return
        winforms, _drawing = _load_winforms()
        form = self._pet_form
        screen_x = int(form.Left) + int(args.X)
        screen_y = int(form.Top) + int(args.Y)
        dx = screen_x - self._press_screen[0]
        dy = screen_y - self._press_screen[1]
        if abs(dx) < DRAG_THRESHOLD and abs(dy) < DRAG_THRESHOLD and not self._moved:
            return
        self._moved = True
        next_x = int(form.Left) + int(args.X) - self._drag_origin[0]
        next_y = int(form.Top) + int(args.Y) - self._drag_origin[1]
        next_x, next_y = clamp_origin(
            next_x, next_y, PET_WINDOW_SIZE, PET_WINDOW_SIZE, _work_area(winforms)
        )
        form.Left = next_x
        form.Top = next_y
        if self._bitmap is not None:
            _update_layered(form, self._bitmap)
        self._sync_bubble()

    def _on_mouse_up(self, _sender: object, args: object) -> None:
        winforms, _drawing = _load_winforms()
        if getattr(args, "Button", None) != winforms.MouseButtons.Left:
            return
        dragged = self._moved
        self._dragging = False
        self._moved = False
        self._persist_state()
        if not dragged:
            self._on_toggle_card()

    def _on_tick(self, _sender: object, _args: object) -> None:
        try:
            self._refresh_winforms()
        except Exception:
            get_logger().exception("pet_refresh_failed")

    def _sync_bubble(self) -> None:
        pet = self._pet_form
        bubble = self._bubble_form
        if pet is None or bubble is None or self._hidden:
            return
        text_visible = self._bubble_bitmap is not None
        if not text_visible:
            bubble.Hide()
            return
        winforms, _drawing = _load_winforms()
        area = _work_area(winforms)
        x = int(pet.Left) + PET_WINDOW_SIZE // 2 - BUBBLE_WIDTH // 2
        y = int(pet.Top) - BUBBLE_HEIGHT - 4
        if y < area[1]:
            y = int(pet.Top) + PET_WINDOW_SIZE + 4
        x, y = clamp_origin(x, y, BUBBLE_WIDTH, BUBBLE_HEIGHT, area)
        bubble.Left = x
        bubble.Top = y
        if not bool(bubble.Visible):
            bubble.Show()
        # 隐藏后再显示，或窗体被重绘后，需要重新提交分层位图。
        if self._bubble_bitmap is not None:
            _update_layered(bubble, self._bubble_bitmap)

    def _paint_pet(self, name: str) -> None:
        drawing = _load_winforms()[1]
        sprite = self._sprites.get(name) or self._sprites.get(SPRITE_IDLE)
        if sprite is None or self._pet_form is None:
            return
        canvas = drawing.Bitmap(PET_WINDOW_SIZE, PET_WINDOW_SIZE, drawing.Imaging.PixelFormat.Format32bppArgb)
        graphics = drawing.Graphics.FromImage(canvas)
        graphics.Clear(drawing.Color.Transparent)
        graphics.InterpolationMode = drawing.Drawing2D.InterpolationMode.HighQualityBicubic
        graphics.DrawImage(sprite, PET_PAD, PET_PAD, PET_SIZE, PET_SIZE)
        graphics.Dispose()
        self._present(self._pet_form, canvas, "_bitmap")

    def _paint_bubble(self, text: str | None) -> None:
        if text is None or self._bubble_form is None:
            self._dispose_bitmap("_bubble_bitmap")
            return
        drawing = _load_winforms()[1]
        canvas = drawing.Bitmap(BUBBLE_WIDTH, BUBBLE_HEIGHT, drawing.Imaging.PixelFormat.Format32bppArgb)
        graphics = drawing.Graphics.FromImage(canvas)
        graphics.Clear(drawing.Color.Transparent)
        graphics.SmoothingMode = drawing.Drawing2D.SmoothingMode.AntiAlias
        graphics.TextRenderingHint = drawing.Text.TextRenderingHint.AntiAliasGridFit
        fill = drawing.SolidBrush(drawing.Color.FromArgb(255, 255, 253, 248))
        border = drawing.Pen(drawing.Color.FromArgb(255, 221, 211, 195))
        rect = drawing.Rectangle(1, 1, BUBBLE_WIDTH - 3, BUBBLE_HEIGHT - 3)
        graphics.FillEllipse(fill, rect)
        graphics.DrawEllipse(border, rect)
        font = drawing.Font("Microsoft YaHei UI", 9.0)
        brush = drawing.SolidBrush(drawing.Color.FromArgb(255, 29, 25, 20))
        layout = drawing.RectangleF(10, 6, BUBBLE_WIDTH - 20, BUBBLE_HEIGHT - 10)
        fmt = drawing.StringFormat()
        fmt.Alignment = drawing.StringAlignment.Center
        fmt.LineAlignment = drawing.StringAlignment.Center
        graphics.DrawString(text, font, brush, layout, fmt)
        font.Dispose()
        brush.Dispose()
        fill.Dispose()
        border.Dispose()
        graphics.Dispose()
        self._present(self._bubble_form, canvas, "_bubble_bitmap")

    def _present(self, form: Any, bitmap: Any, slot: str) -> None:
        previous = getattr(self, slot)
        setattr(self, slot, bitmap)
        try:
            _update_layered(form, bitmap)
        except Exception:
            get_logger().exception("pet_layered_paint_failed")
        if previous is not None:
            try:
                previous.Dispose()
            except Exception:
                get_logger().exception("pet_bitmap_dispose_failed")

    def _load_sprites(self, drawing: Any) -> None:
        folder = sprite_dir()
        for name in (SPRITE_IDLE, SPRITE_HAPPY, SPRITE_URGENT, SPRITE_DRAFT):
            path = folder / f"{name}.png"
            if path.is_file():
                self._sprites[name] = drawing.Bitmap(str(path))
            else:
                get_logger().error("pet_sprite_missing path=%s", path)

    def _persist_state(self) -> None:
        form = self._pet_form
        x = int(form.Left) if form is not None else None
        y = int(form.Top) if form is not None else None
        save_pet_state(hidden=self._hidden, x=x, y=y)

    def _dispose_bitmap(self, slot: str) -> None:
        bitmap = getattr(self, slot)
        setattr(self, slot, None)
        if bitmap is None:
            return
        try:
            bitmap.Dispose()
        except Exception:
            get_logger().exception("pet_bitmap_dispose_failed")

    @staticmethod
    def _stop_timer(timer: Any) -> None:
        if timer is None:
            return
        try:
            timer.Stop()
            timer.Dispose()
        except Exception:
            get_logger().exception("pet_timer_stop_failed")

    @staticmethod
    def _close_form(form: Any) -> None:
        if form is None:
            return
        try:
            form.Close()
            form.Dispose()
        except Exception:
            get_logger().exception("pet_form_close_failed")


def _layered_form(winforms: Any) -> Any:
    form = winforms.Form()
    form.AutoScaleMode = getattr(winforms.AutoScaleMode, "None")
    form.FormBorderStyle = getattr(winforms.FormBorderStyle, "None")
    form.ShowInTaskbar = False
    form.TopMost = True
    form.StartPosition = winforms.FormStartPosition.Manual
    form.MaximizeBox = False
    form.MinimizeBox = False
    return form


def _work_area(winforms: Any) -> tuple[int, int, int, int]:
    area = winforms.Screen.PrimaryScreen.WorkingArea
    return int(area.Left), int(area.Top), int(area.Right), int(area.Bottom)


def _apply_layered_style(form: Any, *, click_through: bool) -> None:
    import ctypes

    hwnd = int(form.Handle.ToInt64())
    user32 = ctypes.windll.user32
    style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
    style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    if click_through:
        style |= WS_EX_TRANSPARENT
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)


def _update_layered(form: Any, bitmap: Any) -> bool:
    """把带透明通道的位图提交给分层窗口；提交成功返回 True。"""
    import ctypes
    from ctypes import wintypes

    drawing = _load_winforms()[1]
    width = int(bitmap.Width)
    height = int(bitmap.Height)
    form.Width = width
    form.Height = height
    hwnd = int(form.Handle.ToInt64())
    user32 = ctypes.windll.user32
    click_through = bool(int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE)) & WS_EX_TRANSPARENT)
    _apply_layered_style(form, click_through=click_through)
    screen_dc = user32.GetDC(0)
    memory_dc = ctypes.windll.gdi32.CreateCompatibleDC(screen_dc)
    bits = ctypes.c_void_p()
    header = _bitmap_info(width, height)
    dib = ctypes.windll.gdi32.CreateDIBSection(
        memory_dc, ctypes.byref(header), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
    )
    old = ctypes.windll.gdi32.SelectObject(memory_dc, dib)
    _copy_premultiplied(bitmap, bits, width, height, drawing)
    blend = _blend_function()
    size = wintypes.SIZE(width, height)
    source = wintypes.POINT(0, 0)
    dest = wintypes.POINT(int(form.Left), int(form.Top))
    user32.UpdateLayeredWindow.restype = wintypes.BOOL

    def submit() -> int:
        """提交当前位图，失败时返回 Win32 错误码，成功返回 0。"""
        updated = user32.UpdateLayeredWindow(
            wintypes.HWND(int(form.Handle.ToInt64())),
            screen_dc,
            ctypes.byref(dest),
            ctypes.byref(size),
            memory_dc,
            ctypes.byref(source),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )
        if updated:
            return 0
        return int(ctypes.GetLastError())

    error = submit()
    if error:
        # 分层窗口在首次提交前被隐藏后，UpdateLayeredWindow 会一直失败，需重置标志。
        current = int(form.Handle.ToInt64())
        exstyle = int(user32.GetWindowLongW(current, GWL_EXSTYLE))
        user32.SetWindowLongW(current, GWL_EXSTYLE, exstyle & ~WS_EX_LAYERED)
        user32.SetWindowLongW(current, GWL_EXSTYLE, exstyle)
        error = submit()
    if error:
        get_logger().error(
            "pet_layered_update_failed err=%s size=%sx%s visible=%s",
            error,
            width,
            height,
            bool(form.Visible),
        )
    ctypes.windll.gdi32.SelectObject(memory_dc, old)
    ctypes.windll.gdi32.DeleteObject(dib)
    ctypes.windll.gdi32.DeleteDC(memory_dc)
    user32.ReleaseDC(0, screen_dc)
    return error == 0


def _copy_premultiplied(bitmap: Any, bits: Any, width: int, height: int, drawing: Any) -> None:
    import ctypes

    rect = drawing.Rectangle(0, 0, width, height)
    locked = bitmap.LockBits(
        rect,
        drawing.Imaging.ImageLockMode.ReadOnly,
        drawing.Imaging.PixelFormat.Format32bppArgb,
    )
    try:
        stride = int(locked.Stride)
        source = ctypes.string_at(locked.Scan0.ToInt64(), stride * height)
        dest = (ctypes.c_char * (width * height * 4)).from_address(bits.value)
        for row in range(height):
            for col in range(width):
                src = row * stride + col * 4
                blue = source[src]
                green = source[src + 1]
                red = source[src + 2]
                alpha = source[src + 3]
                out = (row * width + col) * 4
                dest[out] = bytes([blue * alpha // 255])
                dest[out + 1] = bytes([green * alpha // 255])
                dest[out + 2] = bytes([red * alpha // 255])
                dest[out + 3] = bytes([alpha])
    finally:
        bitmap.UnlockBits(locked)


def _bitmap_info(width: int, height: int) -> Any:
    import ctypes
    from ctypes import wintypes

    class BitmapInfoHeader(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BitmapInfo(ctypes.Structure):
        _fields_ = [("bmiHeader", BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]

    info = BitmapInfo()
    info.bmiHeader.biSize = ctypes.sizeof(BitmapInfoHeader)
    info.bmiHeader.biWidth = width
    info.bmiHeader.biHeight = -height
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32
    info.bmiHeader.biCompression = BI_RGB
    return info


def _blend_function() -> Any:
    import ctypes

    class BlendFunction(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_ubyte),
            ("BlendFlags", ctypes.c_ubyte),
            ("SourceConstantAlpha", ctypes.c_ubyte),
            ("AlphaFormat", ctypes.c_ubyte),
        ]

    blend = BlendFunction()
    blend.BlendOp = AC_SRC_OVER
    blend.BlendFlags = 0
    blend.SourceConstantAlpha = 255
    blend.AlphaFormat = AC_SRC_ALPHA
    return blend


def _load_winforms() -> tuple[Any, Any]:
    import clr

    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Drawing as drawing
    import System.Windows.Forms as winforms

    return winforms, drawing


def _invoke_on_ui(action: Callable[[], None]) -> None:
    try:
        from webview.platforms.winforms import BrowserView
    except ImportError:
        action()
        return
    if not BrowserView.instances:
        action()
        return
    form = next(iter(BrowserView.instances.values()))
    if form is None or not form.InvokeRequired:
        action()
        return
    from System import Action

    form.Invoke(Action(action))
