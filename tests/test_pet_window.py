"""桌宠表情、气泡文案、位置限制、状态文件和分层窗口提交。"""

from __future__ import annotations

import sys

import pytest

from app.pet.window import (
    PET_SIZE_DEFAULT,
    PET_SIZE_MAX,
    PET_SIZE_MIN,
    PEEK_LEFT,
    PEEK_RIGHT,
    bubble_text,
    center_origin,
    clamp_drag_origin,
    clamp_origin,
    display_bubble,
    dock_origin,
    load_pet_state,
    normalize_peek_side,
    pet_agent_id,
    pet_agent_run,
    set_pet_agent_id,
    set_pet_agent_run,
    normalize_pet_size,
    peek_hit_alpha,
    peek_rotation,
    peek_side,
    save_pet_state,
    set_pet_size,
    sprite_name,
    window_size_for,
)


def test_bubble_asks_login_without_task_text() -> None:
    text = bubble_text({"logged_in": False, "detail": "请先登录"})
    assert text == "请先登录"


def test_bubble_prefers_overdue() -> None:
    snapshot = {
        "logged_in": True,
        "counts": {"overdue": 2, "remaining": 5, "done_today": 0, "drafts": 0},
    }
    assert bubble_text(snapshot) == "逾期 2 件啦!"


def test_bubble_remaining_and_clear() -> None:
    remaining = {
        "logged_in": True,
        "counts": {"overdue": 0, "remaining": 3, "done_today": 1, "drafts": 0},
    }
    cleared = {
        "logged_in": True,
        "counts": {"overdue": 0, "remaining": 0, "done_today": 2, "drafts": 0},
    }
    assert bubble_text(remaining) == "还差 3 件"
    assert bubble_text(cleared) is None


def test_sprite_follows_task_state() -> None:
    logged_out = {"logged_in": False}
    overdue = {"logged_in": True, "counts": {"overdue": 1, "remaining": 1, "done_today": 0}}
    cleared = {"logged_in": True, "counts": {"overdue": 0, "remaining": 0, "done_today": 2}}
    idle = {"logged_in": True, "counts": {"overdue": 0, "remaining": 2, "done_today": 0}}
    assert sprite_name(logged_out) == "sheep_idle"
    assert sprite_name(overdue) == "sheep_urgent"
    assert sprite_name(cleared) == "sheep_happy"
    assert sprite_name(idle) == "sheep_idle"
    assert sprite_name(idle, happy=True) == "sheep_happy"


def test_clamp_origin_keeps_window_inside_work_area() -> None:
    area = (0, 0, 1920, 1040)
    assert clamp_origin(-40, -10, 100, 100, area) == (0, 0)
    assert clamp_origin(1900, 1000, 100, 100, area) == (1820, 940)


def test_peek_helpers_snap_tuck_and_reveal() -> None:
    area = (0, 0, 1920, 1040)
    assert peek_side(0, 100, area) == PEEK_LEFT
    assert peek_side(8, 100, area) == PEEK_LEFT
    assert peek_side(9, 100, area) is None
    assert peek_side(1820, 100, area) == PEEK_RIGHT
    assert peek_side(1812, 100, area) == PEEK_RIGHT
    assert peek_side(1811, 100, area) is None
    assert dock_origin(PEEK_LEFT, -10, 100, area) == (0, 0)
    assert dock_origin(PEEK_RIGHT, 1000, 100, area) == (1820, 940)
    assert dock_origin(PEEK_LEFT, 20, 100, area) == (0, 20)
    assert dock_origin(PEEK_RIGHT, 20, 100, area) == (1820, 20)
    assert clamp_drag_origin(-80, -10, 100, 100, area) == (-50, 0)
    assert clamp_drag_origin(1900, 1000, 100, 100, area) == (1870, 940)
    assert normalize_peek_side("left") == PEEK_LEFT
    assert normalize_peek_side("up") is None


def test_peek_rotation_points_head_inward() -> None:
    assert peek_rotation(PEEK_RIGHT) == -90.0
    assert peek_rotation(PEEK_LEFT) == 90.0


def test_peek_hit_alpha_only_when_revealed() -> None:
    assert peek_hit_alpha(None, False) == 0
    assert peek_hit_alpha(None, True) == 0
    assert peek_hit_alpha(PEEK_LEFT, False) == 0
    assert peek_hit_alpha(PEEK_LEFT, True) == 1
    assert peek_hit_alpha(PEEK_RIGHT, True) == 1


def test_center_origin_places_window_in_the_middle() -> None:
    area = (0, 0, 1920, 1040)
    assert center_origin(100, area) == (910, 470)
    assert center_origin(2000, area) == (0, 0)


def test_pet_state_roundtrip(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    save_pet_state(hidden=True, x=120, y=340)
    loaded = load_pet_state()
    assert loaded == {
        "hidden": True,
        "x": 120,
        "y": 340,
        "enabled": True,
        "stroll_enabled": True,
        "size": PET_SIZE_DEFAULT,
        "peek_side": None,
        "agent_id": "",
        "agent_run": {},
    }
    raw = (tmp_path / "pet.json").read_text(encoding="utf-8")
    assert "title" not in raw
    assert "task" not in raw


def test_pet_state_write_is_atomic(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    save_pet_state(hidden=False, x=10, y=20)
    original = (tmp_path / "pet.json").read_text(encoding="utf-8")
    assert not (tmp_path / "pet.json.tmp").exists()

    def boom(self: object, _target: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("pathlib.Path.replace", boom)
    save_pet_state(hidden=True, x=30, y=40)

    assert (tmp_path / "pet.json").read_text(encoding="utf-8") == original
    assert not (tmp_path / "pet.json.tmp").exists()


def test_pet_state_legacy_file_defaults_enabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    (tmp_path / "pet.json").write_text(
        '{"hidden": true, "x": 8, "y": 16}',
        encoding="utf-8",
    )
    loaded = load_pet_state()
    assert loaded == {
        "hidden": True,
        "x": 8,
        "y": 16,
        "enabled": True,
        "stroll_enabled": True,
        "size": PET_SIZE_DEFAULT,
        "peek_side": None,
        "agent_id": "",
        "agent_run": {},
    }


def test_pet_state_keeps_enabled_when_saving_position(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    save_pet_state(hidden=False, x=10, y=20, enabled=False)
    save_pet_state(hidden=True, x=30, y=40)
    loaded = load_pet_state()
    assert loaded == {
        "hidden": True,
        "x": 30,
        "y": 40,
        "enabled": False,
        "stroll_enabled": True,
        "size": PET_SIZE_DEFAULT,
        "peek_side": None,
        "agent_id": "",
        "agent_run": {},
    }


def test_pet_size_defaults_and_clamps(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    assert load_pet_state()["size"] == PET_SIZE_DEFAULT
    assert normalize_pet_size("big") == PET_SIZE_DEFAULT
    assert normalize_pet_size(True) == PET_SIZE_DEFAULT
    assert normalize_pet_size(10) == PET_SIZE_MIN
    assert normalize_pet_size(200) == PET_SIZE_MAX
    assert set_pet_size(96) == 96
    assert load_pet_state()["size"] == 96
    save_pet_state(hidden=True, x=11, y=22)
    assert load_pet_state()["size"] == 96
    (tmp_path / "pet.json").write_text('{"hidden": false, "size": 40}', encoding="utf-8")
    assert load_pet_state()["size"] == PET_SIZE_MIN
    assert window_size_for(PET_SIZE_DEFAULT) == PET_SIZE_DEFAULT + 44


def test_pet_state_saves_and_keeps_peek_side(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    save_pet_state(hidden=False, x=-50, y=20, peek_side="left")
    assert load_pet_state()["peek_side"] == "left"
    save_pet_state(hidden=True, x=-50, y=20)
    assert load_pet_state()["peek_side"] == "left"
    save_pet_state(hidden=False, x=10, y=20, peek_side=None)
    assert load_pet_state()["peek_side"] is None
    (tmp_path / "pet.json").write_text('{"hidden": false, "peek_side": "up"}', encoding="utf-8")
    assert load_pet_state()["peek_side"] is None


def test_pet_agent_id_roundtrip_and_survives_position_save(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    assert pet_agent_id() == ""
    assert set_pet_agent_id("claude") == "claude"
    save_pet_state(hidden=True, x=4, y=8)
    assert pet_agent_id() == "claude"
    assert set_pet_agent_id("not a valid id") == ""


def test_pet_agent_run_roundtrip_and_survives_position_save(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    saved = set_pet_agent_run("claude", "sonnet", "high", "plan")
    assert saved == {"model": "sonnet", "effort": "high", "mode": "plan"}
    save_pet_state(hidden=True, x=4, y=8)
    assert pet_agent_run("claude") == {"model": "sonnet", "effort": "high", "mode": "plan"}
    assert pet_agent_id() == ""
    assert set_pet_agent_run("claude", "bad model", "high", "plan")["model"] == ""


def test_pet_state_keeps_stroll_when_saving_position(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    save_pet_state(hidden=False, x=10, y=20, stroll_enabled=False)
    save_pet_state(hidden=True, x=30, y=40)
    loaded = load_pet_state()
    assert loaded["stroll_enabled"] is False
    raw = (tmp_path / "pet.json").read_text(encoding="utf-8")
    assert "title" not in raw
    assert "task" not in raw


def test_display_bubble_prefers_reaction_and_hides_when_sleeping() -> None:
    snapshot = {
        "logged_in": True,
        "counts": {"overdue": 0, "remaining": 3, "done_today": 0, "drafts": 0},
    }
    assert display_bubble(snapshot, reaction="咩~") == "咩~"
    assert display_bubble(snapshot, dragging=True) == "呀~ 飞起来啦!"
    assert display_bubble(snapshot, sleeping=True) is None
    assert display_bubble(snapshot) == "还差 3 件"


def test_display_bubble_prefers_due_reminder_over_status() -> None:
    snapshot = {
        "logged_in": True,
        "counts": {"overdue": 2, "remaining": 5, "done_today": 0, "drafts": 0},
    }
    reminder = "写周报还有1小时，记得做"
    assert display_bubble(snapshot, reaction=reminder) == reminder
    assert display_bubble(snapshot) == "逾期 2 件啦!"


@pytest.mark.skipif(sys.platform != "win32", reason="分层窗口仅 Windows")
def test_loaded_sprite_does_not_lock_source_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    from app.core.paths import static_dir
    from app.pet.profile import save_image
    from app.pet.window import _bitmap_from_path, _load_winforms
    from tests.test_pet_profile import png_bytes

    source = static_dir() / "pet" / "sheep_idle.png"
    save_image("idle", source.read_bytes())
    custom = tmp_path / "pet_custom" / "idle.png"
    _drawing = _load_winforms()[1]
    bitmap = _bitmap_from_path(_drawing, custom)
    assert bitmap is not None
    try:
        custom.write_bytes(png_bytes())
        assert custom.is_file()
    finally:
        bitmap.Dispose()


@pytest.mark.skipif(sys.platform != "win32", reason="分层窗口仅 Windows")
@pytest.mark.parametrize(
    ("click_through", "width", "height"),
    [(True, 220, 36), (False, 100, 100)],
)
def test_layered_update_after_hide_before_first_paint(
    click_through: bool, width: int, height: int
) -> None:
    from app.pet.window import (
        _apply_layered_style,
        _layered_form,
        _load_winforms,
        _update_layered,
    )

    winforms, drawing = _load_winforms()
    form = _layered_form(winforms)
    form.Width = width
    form.Height = height
    form.Left = 40
    form.Top = 40
    form.Show()
    _apply_layered_style(form, click_through=click_through)
    bitmap = drawing.Bitmap(width, height, drawing.Imaging.PixelFormat.Format32bppArgb)
    graphics = drawing.Graphics.FromImage(bitmap)
    graphics.Clear(drawing.Color.Transparent)
    graphics.Dispose()
    try:
        form.Hide()
        assert _update_layered(form, bitmap) is True
        form.Show()
        assert _update_layered(form, bitmap) is True
    finally:
        form.Close()
        form.Dispose()
        bitmap.Dispose()
