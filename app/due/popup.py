"""截止提醒大卡片：在屏幕右下角显示置顶弹窗，关掉后才返回。"""

from __future__ import annotations

import sys
from typing import Any

from app.core.logging_setup import get_logger

WINDOWS_PLATFORM = "win32"
POPUP_WIDTH = 420
POPUP_HEIGHT = 168
POPUP_MARGIN = 20
POPUP_RADIUS = 12
POPUP_TITLE = "截止提醒"
POPUP_OK_TEXT = "知道了"
POPUP_CLOSE_TEXT = "×"
FONT_FAMILY = "Microsoft YaHei UI"
TITLE_FONT_SIZE = 16.0
BODY_FONT_SIZE = 13.0
BUTTON_FONT_SIZE = 11.0
CLOSE_FONT_SIZE = 14.0
PAD_X = 20
TITLE_TOP = 16
TITLE_WIDTH = 320
TITLE_HEIGHT = 28
CLOSE_WIDTH = 36
CLOSE_HEIGHT = 32
CLOSE_RIGHT_INSET = 48
CLOSE_TOP = 12
BODY_TOP = 52
BODY_HEIGHT = 56
OK_WIDTH = 96
OK_HEIGHT = 34
OK_RIGHT_INSET = 116
OK_BOTTOM_INSET = 50
BORDER_INSET = 1
BACK_COLOR = (255, 253, 248)
TEXT_COLOR = (29, 25, 20)
MUTED_COLOR = (109, 101, 91)
LINE_COLOR = (221, 211, 195)
ACCENT_COLOR = (196, 83, 42)
ACCENT_TEXT = (255, 250, 246)


def popup_origin(
    width: int,
    height: int,
    area: tuple[int, int, int, int],
    margin: int = POPUP_MARGIN,
) -> tuple[int, int]:
    """把弹窗放到工作区右下角，并保证整窗仍在工作区内。"""
    left, top, right, bottom = area
    x = right - width - margin
    y = bottom - height - margin
    max_x = max(left, right - width)
    max_y = max(top, bottom - height)
    return min(max(x, left), max_x), min(max(y, top), max_y)


def show_due_card(message: str, title: str = POPUP_TITLE) -> None:
    """显示提醒卡片，直到用户关闭。"""
    if sys.platform != WINDOWS_PLATFORM:
        return
    text = str(message or "").strip()
    if not text:
        return
    heading = str(title or "").strip() or POPUP_TITLE
    try:
        _show_due_card_winforms(text, heading)
    except Exception:
        get_logger().exception("due_popup_show_failed")


def _show_due_card_winforms(message: str, title: str) -> None:
    winforms, drawing = _load_winforms()
    form = _build_card(winforms, drawing, message, title)
    try:
        form.ShowDialog()
    finally:
        form.Dispose()


def _build_card(winforms: Any, drawing: Any, message: str, title: str) -> Any:
    form = _create_form(winforms, drawing, title)
    _add_card_controls(winforms, drawing, form, message, title)
    form.Paint += lambda _sender, event: _paint_border(drawing, event)
    return form


def _create_form(winforms: Any, drawing: Any, title: str) -> Any:
    form = winforms.Form()
    form.Text = title
    form.FormBorderStyle = getattr(winforms.FormBorderStyle, "None")
    form.StartPosition = winforms.FormStartPosition.Manual
    form.ShowInTaskbar = False
    form.TopMost = True
    form.Width = POPUP_WIDTH
    form.Height = POPUP_HEIGHT
    form.BackColor = _rgb(drawing, BACK_COLOR)
    area = _work_area(winforms)
    form.Left, form.Top = popup_origin(POPUP_WIDTH, POPUP_HEIGHT, area)
    _apply_round_region(drawing, form)
    return form


def _add_card_controls(
    winforms: Any, drawing: Any, form: Any, message: str, title: str
) -> None:
    form.Controls.Add(_title_label(winforms, drawing, form, title))
    form.Controls.Add(_close_button(winforms, drawing, form))
    form.Controls.Add(_body_label(winforms, drawing, form, message))
    form.Controls.Add(_ok_button(winforms, drawing, form))


def _title_label(winforms: Any, drawing: Any, form: Any, heading: str) -> Any:
    title = winforms.Label()
    title.Text = heading
    title.AutoSize = False
    title.Left = PAD_X
    title.Top = TITLE_TOP
    title.Width = TITLE_WIDTH
    title.Height = TITLE_HEIGHT
    title.Font = _font(drawing, TITLE_FONT_SIZE, bold=True)
    title.ForeColor = _rgb(drawing, TEXT_COLOR)
    title.BackColor = form.BackColor
    return title


def _close_button(winforms: Any, drawing: Any, form: Any) -> Any:
    close_btn = winforms.Button()
    close_btn.Text = POPUP_CLOSE_TEXT
    close_btn.Width = CLOSE_WIDTH
    close_btn.Height = CLOSE_HEIGHT
    close_btn.Left = POPUP_WIDTH - CLOSE_RIGHT_INSET
    close_btn.Top = CLOSE_TOP
    _style_flat_button(winforms, close_btn)
    close_btn.Font = _font(drawing, CLOSE_FONT_SIZE)
    close_btn.ForeColor = _rgb(drawing, MUTED_COLOR)
    close_btn.BackColor = form.BackColor
    close_btn.Click += lambda _sender, _event: form.Close()
    return close_btn


def _body_label(winforms: Any, drawing: Any, form: Any, message: str) -> Any:
    body = winforms.Label()
    body.Text = message
    body.AutoSize = False
    body.Left = PAD_X
    body.Top = BODY_TOP
    body.Width = POPUP_WIDTH - PAD_X * 2
    body.Height = BODY_HEIGHT
    body.Font = _font(drawing, BODY_FONT_SIZE)
    body.ForeColor = _rgb(drawing, TEXT_COLOR)
    body.BackColor = form.BackColor
    return body


def _ok_button(winforms: Any, drawing: Any, form: Any) -> Any:
    ok_btn = winforms.Button()
    ok_btn.Text = POPUP_OK_TEXT
    ok_btn.Width = OK_WIDTH
    ok_btn.Height = OK_HEIGHT
    ok_btn.Left = POPUP_WIDTH - OK_RIGHT_INSET
    ok_btn.Top = POPUP_HEIGHT - OK_BOTTOM_INSET
    _style_flat_button(winforms, ok_btn)
    ok_btn.Font = _font(drawing, BUTTON_FONT_SIZE)
    ok_btn.ForeColor = _rgb(drawing, ACCENT_TEXT)
    ok_btn.BackColor = _rgb(drawing, ACCENT_COLOR)
    ok_btn.Click += lambda _sender, _event: form.Close()
    return ok_btn


def _style_flat_button(winforms: Any, button: Any) -> None:
    button.FlatStyle = winforms.FlatStyle.Flat
    button.FlatAppearance.BorderSize = 0


def _apply_round_region(drawing: Any, form: Any) -> None:
    path = _rounded_path(drawing, POPUP_WIDTH, POPUP_HEIGHT, POPUP_RADIUS, 0)
    form.Region = drawing.Region(path)
    path.Dispose()


def _paint_border(drawing: Any, event: Any) -> None:
    drawing2d = drawing.Drawing2D
    event.Graphics.SmoothingMode = drawing2d.SmoothingMode.AntiAlias
    pen = drawing.Pen(_rgb(drawing, LINE_COLOR), BORDER_INSET)
    path = _rounded_path(
        drawing,
        POPUP_WIDTH - BORDER_INSET,
        POPUP_HEIGHT - BORDER_INSET,
        POPUP_RADIUS,
        0,
    )
    event.Graphics.DrawPath(pen, path)
    path.Dispose()
    pen.Dispose()


def _rounded_path(
    drawing: Any, width: int, height: int, radius: int, inset: int
) -> Any:
    path = drawing.Drawing2D.GraphicsPath()
    diameter = radius * 2
    right = inset + width - diameter - BORDER_INSET
    bottom = inset + height - diameter - BORDER_INSET
    path.AddArc(inset, inset, diameter, diameter, 180, 90)
    path.AddArc(right, inset, diameter, diameter, 270, 90)
    path.AddArc(right, bottom, diameter, diameter, 0, 90)
    path.AddArc(inset, bottom, diameter, diameter, 90, 90)
    path.CloseFigure()
    return path


def _work_area(winforms: Any) -> tuple[int, int, int, int]:
    area = winforms.Screen.PrimaryScreen.WorkingArea
    return int(area.Left), int(area.Top), int(area.Right), int(area.Bottom)


def _font(drawing: Any, size: float, bold: bool = False) -> Any:
    style = drawing.FontStyle.Bold if bold else drawing.FontStyle.Regular
    return drawing.Font(FONT_FAMILY, size, style)


def _rgb(drawing: Any, color: tuple[int, int, int]) -> Any:
    return drawing.Color.FromArgb(color[0], color[1], color[2])


def _load_winforms() -> tuple[Any, Any]:
    import clr

    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Drawing as drawing
    import System.Windows.Forms as winforms

    return winforms, drawing
