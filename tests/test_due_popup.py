"""截止提醒大卡片的尺寸和右下角落点。"""

from __future__ import annotations

from app.due_popup import POPUP_HEIGHT, POPUP_MARGIN, POPUP_WIDTH, popup_origin


def test_popup_card_is_larger_than_message_box() -> None:
    assert POPUP_WIDTH >= 400
    assert POPUP_HEIGHT >= 160


def test_popup_origin_places_card_at_bottom_right() -> None:
    area = (0, 0, 1920, 1040)
    x, y = popup_origin(POPUP_WIDTH, POPUP_HEIGHT, area)
    assert x == 1920 - POPUP_WIDTH - POPUP_MARGIN
    assert y == 1040 - POPUP_HEIGHT - POPUP_MARGIN


def test_popup_origin_stays_inside_small_work_area() -> None:
    area = (40, 20, 400, 160)
    x, y = popup_origin(POPUP_WIDTH, POPUP_HEIGHT, area, margin=20)
    assert x == 40
    assert y == 20


def test_popup_origin_uses_work_area_offset() -> None:
    area = (100, 40, 2020, 1080)
    x, y = popup_origin(POPUP_WIDTH, POPUP_HEIGHT, area)
    assert x == 2020 - POPUP_WIDTH - POPUP_MARGIN
    assert y == 1080 - POPUP_HEIGHT - POPUP_MARGIN
