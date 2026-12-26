"""Windows 透明小羊窗口：按任务状态和动作变形绘制，并显示可穿透的状态气泡。"""

from __future__ import annotations

import json
import math
import random
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.core.paths import data_dir, pet_state_path
from app.pet.motion import (
    ACTION_DANCE,
    ACTION_EAT,
    ACTION_HAPPY,
    ACTION_IDLE,
    ACTION_PETTED,
    ACTION_SLEEP,
    ACTION_SPIN,
    ACTION_URGENT,
    ACTION_STRETCH,
    ACTION_WALK,
    BEHAVIOR_DANCE,
    BEHAVIOR_EAT,
    BEHAVIOR_FLIP,
    BEHAVIOR_SLEEP,
    BEHAVIOR_SPIN,
    BEHAVIOR_STRETCH,
    BEHAVIOR_WALK,
    HOVER_SCALE,
    SPRITE_DRAFT,
    SPRITE_HAPPY,
    SPRITE_IDLE,
    SPRITE_URGENT,
    cake_overlay,
    choose_idle_behavior,
    effective_action,
    has_urgent_work,
    jump_offset,
    land_factor,
    motion_frame,
    particle_overlay,
    should_stretch_while_sleeping,
    sleep_marks,
    smoothstep,
    stroll_target_x,
    walk_puff,
)
from app.pet.profile import (
    PetText,
    builtin_sprite_path,
    pet_text,
    revision,
    sprite_path,
)

WINDOWS_PLATFORM = "win32"
PET_SIZE_DEFAULT = 84
PET_SIZE_MIN = 56
PET_SIZE_MAX = 132
PET_SIZE_STEP = 2
PET_SIZE = PET_SIZE_DEFAULT
PET_PAD = 22
PET_WINDOW_SIZE = PET_SIZE + PET_PAD * 2
BUBBLE_WIDTH = 320
BUBBLE_HEIGHT = 56
DUE_REMINDER_BUBBLE_S = 6.0
DROP_NOTE_BUBBLE_S = 4.0
SCREEN_MARGIN = 16
DRAG_THRESHOLD = 4
REFRESH_MS = 1500
ANIM_MS = 33
STROLL_STEP_MS = 30
WELCOME_DELAY_MS = 350
BEHAVIOR_MIN_S = 6.0
BEHAVIOR_MAX_S = 12.5
RUB_DISTANCE = 115.0
RUB_WINDOW_S = 0.85
RUB_COOLDOWN_S = 2.6
SLEEP_BUBBLE_S = 2.0
EAT_SPARK_S = 1.1
EAT_CHEW_BUBBLE_S = 2.3
EAT_DONE_S = 3.9
DRAG_TILT_SCALE = 1.4
DRAG_TILT_MAX = 24.0
PARTICLE_LIFE_PAD = 0.2
STROLL_EDGE = 6
PEEK_LEFT = "left"
PEEK_RIGHT = "right"
PEEK_SNAP = 8
PEEK_KEEP = object()
PEEK_HIT_ALPHA = 1
PEEK_HEAD_RATIO = 0.62
PEEK_BREATH_PX = 1.6
ALPHA_HIT_MIN = 16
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


@dataclass
class _Particle:
    """一颗上浮粒子的出生时间和轨迹。"""

    symbol: str
    start: float
    offset_x: float
    drift_x: float
    rise: float
    duration: float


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


def display_bubble(
    snapshot: dict[str, Any],
    *,
    reaction: str | None = None,
    dragging: bool = False,
    sleeping: bool = False,
) -> str | None:
    """反应气泡优先；拖拽时提示飞起来；睡觉时不显示任务气泡。"""
    if dragging:
        return "呀~ 飞起来啦!"
    if reaction:
        return reaction
    if sleeping:
        return None
    return bubble_text(snapshot)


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


def clamp_drag_origin(
    x: int, y: int, width: int, height: int, area: tuple[int, int, int, int]
) -> tuple[int, int]:
    """拖拽时左右允许半窗出屏，上下仍留在工作区内。"""
    left, top, right, bottom = area
    hidden = width // 2
    min_x = left - hidden
    max_x = right - (width - hidden)
    max_y = max(top, bottom - height)
    return min(max(x, min_x), max(min_x, max_x)), min(max(y, top), max_y)


def peek_side(x: int, window: int, area: tuple[int, int, int, int]) -> str | None:
    """窗口靠近工作区左缘或右缘时返回贴边方向。"""
    left, _top, right, _bottom = area
    if x <= left + PEEK_SNAP:
        return PEEK_LEFT
    if x + window >= right - PEEK_SNAP:
        return PEEK_RIGHT
    return None


def dock_origin(
    side: str, y: int, window: int, area: tuple[int, int, int, int]
) -> tuple[int, int]:
    """贴边时的窗口位置：整窗留在工作区内，紧贴左缘或右缘。"""
    left, _top, right, _bottom = area
    x = left if side == PEEK_LEFT else right - window
    return clamp_origin(x, y, window, window, area)


def peek_rotation(side: str) -> float:
    """贴边探头时的旋转角：右侧逆时针 90 度，左侧顺时针 90 度，头顶朝屏幕内。"""
    return -90.0 if side == PEEK_RIGHT else 90.0


def peek_hit_alpha(side: str | None, revealed: bool) -> int:
    """贴边滑出时返回窗口底色 alpha，其余时间为 0。"""
    if side is not None and revealed:
        return PEEK_HIT_ALPHA
    return 0


def center_origin(window: int, area: tuple[int, int, int, int]) -> tuple[int, int]:
    """把窗口放到工作区正中间，并夹紧到可见范围。"""
    left, top, right, bottom = area
    x = left + (right - left - window) // 2
    y = top + (bottom - top - window) // 2
    return clamp_origin(x, y, window, window, area)


def normalize_peek_side(value: object) -> str | None:
    """只接受 left / right；其它值视为未探头。"""
    if value == PEEK_LEFT or value == PEEK_RIGHT:
        return str(value)
    return None


def normalize_pet_size(value: object) -> int:
    """把桌宠大小夹紧到允许范围；非法值返回默认大小。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return PET_SIZE_DEFAULT
    return max(PET_SIZE_MIN, min(PET_SIZE_MAX, value))


def window_size_for(size: int) -> int:
    """按桌宠大小计算透明窗口边长。"""
    return normalize_pet_size(size) + PET_PAD * 2


def _default_pet_state() -> dict[str, Any]:
    return {
        "hidden": False,
        "x": None,
        "y": None,
        "enabled": True,
        "stroll_enabled": True,
        "size": PET_SIZE_DEFAULT,
        "peek_side": None,
        "agent_id": "",
        "agent_run": {},
    }


def load_pet_state() -> dict[str, Any]:
    """读取桌宠位置、显隐、启用、自主散步开关、大小、贴边探头和上次选的 Agent。"""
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
    stroll = payload.get("stroll_enabled")
    return {
        "hidden": bool(payload.get("hidden")),
        "x": int(x) if isinstance(x, int) else None,
        "y": int(y) if isinstance(y, int) else None,
        "enabled": True if enabled is None else bool(enabled),
        "stroll_enabled": True if stroll is None else bool(stroll),
        "size": normalize_pet_size(payload.get("size")),
        "peek_side": normalize_peek_side(payload.get("peek_side")),
        "agent_id": normalize_agent_id(payload.get("agent_id")),
        "agent_run": normalize_agent_run(payload.get("agent_run")),
    }


def save_pet_state(
    *,
    hidden: bool,
    x: int | None,
    y: int | None,
    enabled: bool | None = None,
    stroll_enabled: bool | None = None,
    size: int | None = None,
    peek_side: object = PEEK_KEEP,
    agent_id: object = PEEK_KEEP,
    agent_run: object = PEEK_KEEP,
) -> None:
    """把桌宠位置、显隐、启用、自主散步开关、大小、贴边探头和 Agent 选择写入 data/pet.json。"""
    current = load_pet_state()
    payload = {
        "hidden": bool(hidden),
        "x": x,
        "y": y,
        "enabled": current["enabled"] if enabled is None else bool(enabled),
        "stroll_enabled": (
            current["stroll_enabled"] if stroll_enabled is None else bool(stroll_enabled)
        ),
        "size": current["size"] if size is None else normalize_pet_size(size),
        "peek_side": (
            current["peek_side"] if peek_side is PEEK_KEEP else normalize_peek_side(peek_side)
        ),
        "agent_id": (
            current["agent_id"] if agent_id is PEEK_KEEP else normalize_agent_id(agent_id)
        ),
        "agent_run": (
            current["agent_run"] if agent_run is PEEK_KEEP else normalize_agent_run(agent_run)
        ),
    }
    path = pet_state_path()
    tmp = path.with_suffix(".json.tmp")
    try:
        data_dir()
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        get_logger().exception("pet_state_write_failed")
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            get_logger().exception("pet_state_tmp_cleanup_failed")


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
        stroll_enabled=bool(state["stroll_enabled"]),
        size=int(state["size"]),
    )
    return pet_enabled()


def normalize_agent_id(value: object) -> str:
    """把保存的 Agent id 收成短字符串；非法值返回空串。"""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > 40:
        return ""
    if not all(ch.isalnum() or ch in {"-", "_"} for ch in text):
        return ""
    return text


MAX_RUN_VALUE_CHARS = 80


def normalize_run_value(value: object) -> str:
    """把保存的模型、强度或模式收成短字符串；非法值返回空串。"""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > MAX_RUN_VALUE_CHARS:
        return ""
    if not all(ch.isalnum() or ch in {".", "_", "/", ":", "+", "-"} for ch in text):
        return ""
    return text


def normalize_agent_run(value: object) -> dict[str, dict[str, str]]:
    """按 Agent 整理上次选的模型、强度和模式。"""
    if not isinstance(value, dict):
        return {}
    items: dict[str, dict[str, str]] = {}
    for raw_id, raw_run in value.items():
        harness_id = normalize_agent_id(raw_id)
        if not harness_id or not isinstance(raw_run, dict):
            continue
        items[harness_id] = {
            "model": normalize_run_value(raw_run.get("model")),
            "effort": normalize_run_value(raw_run.get("effort")),
            "mode": normalize_run_value(raw_run.get("mode")),
        }
    return items


def pet_agent_id() -> str:
    """上次在今日卡片选中的 Agent id。"""
    return str(load_pet_state()["agent_id"])


def set_pet_agent_id(agent_id: str) -> str:
    """保存今日卡片选中的 Agent，并保留已有位置、显隐和开关。"""
    state = load_pet_state()
    save_pet_state(
        hidden=bool(state["hidden"]),
        x=state["x"],
        y=state["y"],
        enabled=bool(state["enabled"]),
        stroll_enabled=bool(state["stroll_enabled"]),
        size=int(state["size"]),
        peek_side=state["peek_side"],
        agent_id=agent_id,
    )
    return pet_agent_id()


def pet_agent_run(harness_id: str) -> dict[str, str]:
    """上次为该 Agent 选中的模型、强度和模式。"""
    wanted = normalize_agent_id(harness_id)
    stored = load_pet_state()["agent_run"]
    if not wanted or not isinstance(stored, dict):
        return {"model": "", "effort": "", "mode": ""}
    current = stored.get(wanted)
    if not isinstance(current, dict):
        return {"model": "", "effort": "", "mode": ""}
    return {
        "model": str(current.get("model") or ""),
        "effort": str(current.get("effort") or ""),
        "mode": str(current.get("mode") or ""),
    }


def set_pet_agent_run(
    harness_id: str,
    model: str = "",
    effort: str = "",
    mode: str = "",
) -> dict[str, str]:
    """保存该 Agent 的模型、强度和模式，并保留已有位置、显隐和开关。"""
    wanted = normalize_agent_id(harness_id)
    if not wanted:
        return {"model": "", "effort": "", "mode": ""}
    state = load_pet_state()
    runs = dict(state["agent_run"])
    runs[wanted] = {
        "model": normalize_run_value(model),
        "effort": normalize_run_value(effort),
        "mode": normalize_run_value(mode),
    }
    save_pet_state(
        hidden=bool(state["hidden"]),
        x=state["x"],
        y=state["y"],
        enabled=bool(state["enabled"]),
        stroll_enabled=bool(state["stroll_enabled"]),
        size=int(state["size"]),
        peek_side=state["peek_side"],
        agent_id=state["agent_id"],
        agent_run=runs,
    )
    return pet_agent_run(wanted)


def pet_size() -> int:
    """当前桌宠大小。"""
    return int(load_pet_state()["size"])


def set_pet_size(size: int) -> int:
    """保存桌宠大小，并保留已有位置、显隐和开关。"""
    state = load_pet_state()
    save_pet_state(
        hidden=bool(state["hidden"]),
        x=state["x"],
        y=state["y"],
        enabled=bool(state["enabled"]),
        stroll_enabled=bool(state["stroll_enabled"]),
        size=size,
    )
    return pet_size()


class WindowsPet:
    """在桌面上显示可拖动、会做动作的透明小羊，并把点击交给调用方。"""

    def __init__(
        self,
        on_toggle_card: Callable[[], None],
        on_open_main: Callable[[], None],
        on_hide: Callable[[], None],
        on_quit: Callable[[], None],
        load_snapshot: Callable[[], dict[str, Any]],
        on_drop: Callable[[str, list[str]], None] | None = None,
    ) -> None:
        self._on_toggle_card = on_toggle_card
        self._on_open_main = on_open_main
        self._on_hide = on_hide
        self._on_quit = on_quit
        self._load_snapshot = load_snapshot
        self._on_drop = on_drop
        self._pet_form: Any = None
        self._bubble_form: Any = None
        self._timer: Any = None
        self._anim_timer: Any = None
        self._behavior_timer: Any = None
        self._stroll_timer: Any = None
        self._welcome_timer: Any = None
        self._stroll_item: Any = None
        self._sprites: dict[str, Any] = {}
        self._hidden = False
        self._dragging = False
        self._moved = False
        self._hovered = False
        self._card_open = False
        self._menu_open = False
        self._facing_left = False
        self._stroll_enabled = True
        self._peek_side: str | None = None
        self._peek_revealed = False
        self._size = PET_SIZE_DEFAULT
        self._drag_origin = (0, 0)
        self._press_screen = (0, 0)
        self._last_mouse = (0, 0)
        self._last_done = 0
        self._snapshot: dict[str, Any] = {"logged_in": False, "detail": LOGGED_OUT_BUBBLE}
        self._current_action = ACTION_IDLE
        self._action_started = 0.0
        self._action_until: float | None = None
        self._jump_started = -10.0
        self._land_started = -10.0
        self._drag_tilt = 0.0
        self._reaction: str | None = None
        self._reaction_until = 0.0
        self._sleep_bubble_until = 0.0
        self._eat_stage = 0
        self._particles: list[_Particle] = []
        self._rub_distance = 0.0
        self._rub_window_started = 0.0
        self._last_petted = 0.0
        self._last_rub_point: tuple[int, int] | None = None
        self._stroll_start_x = 0
        self._stroll_target_x = 0
        self._stroll_y = 0
        self._stroll_steps = 1
        self._stroll_step = 0
        self._bitmap: Any = None
        self._bubble_bitmap: Any = None
        self._last_bubble: str | None = None
        self._texts: PetText = pet_text()
        self._profile_revision = revision()
        self._profile_dirty = False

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

    @property
    def window_size(self) -> int:
        """当前桌宠透明窗口边长。"""
        return window_size_for(self._size)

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

    def say(self, text: str) -> bool:
        """用气泡说一句话；窗口未打开或已隐藏时返回 False。"""
        if not self.is_running or self._hidden:
            return False
        message = str(text or "").strip()
        if not message:
            return False
        _invoke_on_ui(lambda: self._say_winforms(message))
        return True

    def _say_winforms(self, text: str) -> None:
        if self._pet_form is None or self._hidden:
            return
        self._wake_if_sleeping()
        self._reveal_peek()
        self._show_reaction(text, DROP_NOTE_BUBBLE_S)
        self._refresh_bubble()
        self._sync_bubble()

    def announce_due(self, text: str) -> bool:
        """用气泡说出截止提醒；窗口未打开或已隐藏时返回 False。"""
        if not self.is_running or self._hidden:
            return False
        message = str(text or "").strip()
        if not message:
            return False
        _invoke_on_ui(lambda: self._announce_due_winforms(message))
        return True

    def _announce_due_winforms(self, text: str) -> None:
        if self._pet_form is None or self._hidden:
            return
        self._wake_if_sleeping()
        self._reveal_peek()
        self._perform_action(
            ACTION_URGENT,
            bubble=text,
            duration=DUE_REMINDER_BUBBLE_S,
            jump=True,
            symbols=["⏰"],
        )
        self._refresh_bubble()
        self._sync_bubble()

    def set_card_open(self, opened: bool) -> None:
        """卡片打开时暂停自主散步和动作。"""
        self._card_open = bool(opened)
        if self._card_open:
            _invoke_on_ui(self._stop_walk)
            _invoke_on_ui(self._reveal_peek)
            return
        _invoke_on_ui(self._tuck_peek_if_idle)

    def set_size(self, size: int) -> None:
        """按新大小重绘桌宠窗口，并保持脚底位置。"""
        if not self.is_running:
            self._size = normalize_pet_size(size)
            return
        _invoke_on_ui(lambda: self._apply_size(size))

    def recenter(self) -> bool:
        """把小羊移到工作区正中间；窗口未就绪时返回 False。"""
        if not self.is_running:
            return False
        _invoke_on_ui(self._recenter_winforms)
        return True

    def _start_winforms(self) -> None:
        if self._pet_form is not None:
            return
        winforms, drawing = _load_winforms()
        self._load_sprites(drawing)
        self._texts = pet_text()
        self._profile_revision = revision()
        self._profile_dirty = False
        state = load_pet_state()
        self._hidden = bool(state["hidden"])
        self._stroll_enabled = bool(state["stroll_enabled"])
        self._size = normalize_pet_size(state["size"])
        self._peek_side = normalize_peek_side(state.get("peek_side"))
        self._peek_revealed = False
        area = _work_area(winforms)
        window = self.window_size
        default_x = area[2] - window - SCREEN_MARGIN
        default_y = area[3] - window - SCREEN_MARGIN
        x = default_x if state["x"] is None else int(state["x"])
        y = default_y if state["y"] is None else int(state["y"])
        if self._peek_side is not None:
            x, y = dock_origin(self._peek_side, y, window, area)
            self._facing_left = self._peek_side == PEEK_RIGHT
        else:
            x, y = clamp_origin(x, y, window, window, area)
        self._bubble_form = self._build_bubble_form(winforms)
        self._pet_form = self._build_pet_form(winforms, x, y)
        self._timer = self._make_timer(winforms, REFRESH_MS, self._on_tick)
        self._anim_timer = self._make_timer(winforms, ANIM_MS, self._on_anim)
        self._behavior_timer = self._make_timer(
            winforms, self._behavior_delay_ms(), self._on_behavior, once=True
        )
        self._welcome_timer = self._make_timer(
            winforms, WELCOME_DELAY_MS, self._on_welcome, once=True
        )
        self._apply_hidden(self._hidden)
        self._refresh_winforms()

    def _stop_winforms(self) -> None:
        self._persist_state()
        self._stop_walk()
        for timer in (
            self._timer,
            self._anim_timer,
            self._behavior_timer,
            self._welcome_timer,
        ):
            self._stop_timer(timer)
        self._timer = None
        self._anim_timer = None
        self._behavior_timer = None
        self._welcome_timer = None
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
        was_hidden = self._hidden
        self._hidden = bool(hidden)
        pet = self._pet_form
        bubble = self._bubble_form
        if pet is None:
            return
        if self._hidden:
            self._stop_walk()
            pet.Hide()
            if bubble is not None:
                bubble.Hide()
        else:
            pet.Show()
            if self._bitmap is not None:
                _update_layered(pet, self._bitmap)
            self._sync_bubble()
            if was_hidden:
                self._trigger_spin(self._texts.back, duration=2.2, symbols=["✨", "❤️"])
        self._persist_state()

    def _refresh_winforms(self) -> None:
        if self._pet_form is None:
            return
        self._maybe_reload_profile()
        snapshot = self._load_snapshot()
        done_today = int((snapshot.get("counts") or {}).get("done_today") or 0)
        if snapshot.get("logged_in") and done_today > self._last_done:
            self._trigger_spin("太棒啦! 完成 +1 🎉", duration=2.4, symbols=["🎉", "✨", "⭐"])
        if snapshot.get("logged_in"):
            self._last_done = done_today
        self._snapshot = snapshot
        self._paint_frame()
        self._refresh_bubble()
        self._sync_bubble()

    def _build_pet_form(self, winforms: Any, x: int, y: int) -> Any:
        form = _layered_form(winforms)
        form.Width = self.window_size
        form.Height = self.window_size
        form.Left = x
        form.Top = y
        form.MouseDown += self._on_mouse_down
        form.MouseMove += self._on_mouse_move
        form.MouseUp += self._on_mouse_up
        form.MouseEnter += self._on_mouse_enter
        form.MouseLeave += self._on_mouse_leave
        if self._on_drop is not None:
            form.AllowDrop = True
            form.DragEnter += self._on_drag_enter
            form.DragLeave += self._on_drag_leave
            form.DragDrop += self._on_drag_drop
        form.ContextMenuStrip = self._build_menu(winforms)
        form.Show()
        _apply_layered_style(form, click_through=False)
        return form

    def _build_menu(self, winforms: Any) -> Any:
        menu = winforms.ContextMenuStrip()
        items = (
            ("摸头", self._trigger_petted),
            ("喂食", self._trigger_eat),
            ("跳舞", self._trigger_dance),
            ("打盹", self._trigger_sleep),
        )
        for label, handler in items:
            entry = winforms.ToolStripMenuItem(label)
            entry.Click += lambda _s, _e, action=handler: action()
            menu.Items.Add(entry)
        stroll_item = winforms.ToolStripMenuItem("自主散步")
        stroll_item.Checked = self._stroll_enabled
        stroll_item.Click += lambda _s, _e: self._toggle_stroll()
        menu.Items.Add(stroll_item)
        self._stroll_item = stroll_item
        menu.Items.Add(winforms.ToolStripSeparator())
        open_item = winforms.ToolStripMenuItem("打开主窗口")
        hide_item = winforms.ToolStripMenuItem(self._texts.hide_label)
        quit_item = winforms.ToolStripMenuItem("退出")
        open_item.Click += lambda _s, _e: self._on_open_main()
        hide_item.Click += lambda _s, _e: self._on_hide()
        quit_item.Click += lambda _s, _e: self._on_quit()
        menu.Items.Add(open_item)
        menu.Items.Add(hide_item)
        menu.Items.Add(quit_item)
        menu.Opening += lambda _s, _e: self._set_menu_open(True)
        menu.Closed += lambda _s, _e: self._set_menu_open(False)
        return menu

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
        self._drag_tilt = 0.0
        self._drag_origin = (int(args.X), int(args.Y))
        self._press_screen = (int(form.Left) + int(args.X), int(form.Top) + int(args.Y))
        self._last_mouse = self._press_screen

    def _on_mouse_move(self, _sender: object, args: object) -> None:
        form = self._pet_form
        if form is None:
            return
        screen_x = int(form.Left) + int(args.X)
        screen_y = int(form.Top) + int(args.Y)
        if not self._dragging:
            self._track_rub(screen_x, screen_y)
            return
        winforms, _drawing = _load_winforms()
        dx = screen_x - self._press_screen[0]
        dy = screen_y - self._press_screen[1]
        if abs(dx) < DRAG_THRESHOLD and abs(dy) < DRAG_THRESHOLD and not self._moved:
            return
        if not self._moved:
            self._stop_walk()
        self._moved = True
        velocity = screen_x - self._last_mouse[0]
        self._last_mouse = (screen_x, screen_y)
        self._drag_tilt = max(-DRAG_TILT_MAX, min(DRAG_TILT_MAX, -velocity * DRAG_TILT_SCALE))
        next_x = int(form.Left) + int(args.X) - self._drag_origin[0]
        next_y = int(form.Top) + int(args.Y) - self._drag_origin[1]
        next_x, next_y = clamp_drag_origin(
            next_x, next_y, self.window_size, self.window_size, _work_area(winforms)
        )
        form.Left = next_x
        form.Top = next_y
        self._paint_frame()
        self._refresh_bubble()
        self._sync_bubble()

    def _on_mouse_up(self, _sender: object, args: object) -> None:
        winforms, _drawing = _load_winforms()
        if getattr(args, "Button", None) != winforms.MouseButtons.Left:
            return
        dragged = self._moved
        self._dragging = False
        self._moved = False
        self._drag_tilt = 0.0
        if dragged:
            self._settle_after_drag()
            self._land_started = time.monotonic()
            self._persist_state()
            self._refresh_bubble()
            self._sync_bubble()
            return
        self._persist_state()
        self._stop_walk()
        self._wake_if_sleeping()
        if self._peek_tucked():
            self._reveal_peek()
            self._persist_state()
            self._refresh_bubble()
            self._sync_bubble()
            return
        self._on_toggle_card()

    def _on_drag_enter(self, _sender: object, args: object) -> None:
        winforms, _drawing = _load_winforms()
        accepted = _drop_has_content(args, winforms)
        effects = winforms.DragDropEffects
        args.Effect = effects.Copy if accepted else getattr(effects, "None")
        if not accepted:
            return
        # 拖放期间不会触发鼠标进入，贴边探头时要主动露出全身才能接住。
        self._stop_walk()
        self._wake_if_sleeping()
        self._reveal_peek()

    def _on_drag_leave(self, _sender: object, _args: object) -> None:
        self._tuck_peek_if_idle()

    def _on_drag_drop(self, _sender: object, args: object) -> None:
        callback = self._on_drop
        if callback is None:
            return
        winforms, _drawing = _load_winforms()
        text, paths = _drop_content(args, winforms)
        self._tuck_peek_if_idle()
        if not text and not paths:
            return
        try:
            callback(text, paths)
        except Exception:
            get_logger().exception("pet_drop_failed")

    def _on_mouse_enter(self, _sender: object, _args: object) -> None:
        self._hovered = True
        self._stop_walk()
        self._wake_if_sleeping()
        self._reveal_peek()
        self._refresh_bubble()
        self._sync_bubble()

    def _on_mouse_leave(self, _sender: object, _args: object) -> None:
        self._hovered = False
        self._last_rub_point = None
        self._rub_distance = 0.0
        self._tuck_peek_if_idle()
        self._refresh_bubble()
        self._sync_bubble()

    def _on_tick(self, _sender: object, _args: object) -> None:
        try:
            self._refresh_winforms()
        except Exception:
            get_logger().exception("pet_refresh_failed")

    def _on_anim(self, _sender: object, _args: object) -> None:
        try:
            if self._hidden or self._pet_form is None:
                return
            self._advance_actions()
            self._paint_frame()
            self._refresh_bubble()
            self._sync_bubble()
        except Exception:
            get_logger().exception("pet_anim_failed")

    def _on_welcome(self, _sender: object, _args: object) -> None:
        if self._hidden:
            return
        self._perform_action(
            ACTION_HAPPY,
            bubble=self._texts.welcome,
            duration=2.0,
            jump=True,
            symbols=["✨"],
        )

    def _on_behavior(self, _sender: object, _args: object) -> None:
        try:
            self._tick_behavior()
        except Exception:
            get_logger().exception("pet_behavior_failed")
        timer = self._behavior_timer
        if timer is None:
            return
        timer.Interval = self._behavior_delay_ms()
        timer.Start()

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
        window = self.window_size
        x = int(pet.Left) + window // 2 - BUBBLE_WIDTH // 2
        y = int(pet.Top) - BUBBLE_HEIGHT - 4
        if y < area[1]:
            y = int(pet.Top) + window + 4
        x, y = clamp_origin(x, y, BUBBLE_WIDTH, BUBBLE_HEIGHT, area)
        bubble.Left = x
        bubble.Top = y
        if not bool(bubble.Visible):
            bubble.Show()
        # 隐藏后再显示，或窗体被重绘后，需要重新提交分层位图。
        if self._bubble_bitmap is not None:
            _update_layered(bubble, self._bubble_bitmap)

    def _paint_frame(self) -> None:
        drawing = _load_winforms()[1]
        if self._pet_form is None:
            return
        window = self.window_size
        canvas = drawing.Bitmap(window, window, drawing.Imaging.PixelFormat.Format32bppArgb)
        graphics = drawing.Graphics.FromImage(canvas)
        alpha = peek_hit_alpha(self._peek_side, self._peek_revealed)
        graphics.Clear(drawing.Color.FromArgb(alpha, 0, 0, 0))
        graphics.InterpolationMode = drawing.Drawing2D.InterpolationMode.HighQualityBicubic
        graphics.SmoothingMode = drawing.Drawing2D.SmoothingMode.AntiAlias
        now = time.monotonic()
        action = effective_action(
            self._snapshot, current_action=self._current_action, dragging=self._moved
        )
        elapsed = max(0.0, now - self._action_started)
        frame = motion_frame(action, now, elapsed, float(self._size), drag_tilt=self._drag_tilt)
        if self._peek_tucked() and not self._moved:
            self._draw_peek_sprite(graphics, frame, now)
        else:
            self._draw_shadow(graphics, drawing, action, frame)
            self._draw_sprite(graphics, frame, now)
            self._draw_overlays(graphics, drawing, action, now, elapsed)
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
        layout = drawing.RectangleF(12, 6, BUBBLE_WIDTH - 24, BUBBLE_HEIGHT - 12)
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
        for name in (SPRITE_IDLE, SPRITE_HAPPY, SPRITE_URGENT, SPRITE_DRAFT):
            bitmap = self._load_one_sprite(drawing, name)
            if bitmap is not None:
                self._sprites[name] = bitmap

    def _load_one_sprite(self, drawing: Any, name: str) -> Any | None:
        path = sprite_path(name)
        loaded = _bitmap_from_path(drawing, path)
        if loaded is not None:
            return loaded
        builtin = builtin_sprite_path(name)
        if builtin != path:
            get_logger().error("pet_sprite_load_failed path=%s", path)
            return _bitmap_from_path(drawing, builtin)
        get_logger().error("pet_sprite_missing path=%s", path)
        return None

    def _maybe_reload_profile(self) -> None:
        current = revision()
        if current == self._profile_revision and not self._profile_dirty:
            return
        if self._menu_open:
            self._profile_dirty = True
            return
        self._reload_profile()

    def _reload_profile(self) -> None:
        drawing = _load_winforms()[1]
        previous_sprites = self._sprites
        self._sprites = {}
        self._load_sprites(drawing)
        for bitmap in previous_sprites.values():
            try:
                bitmap.Dispose()
            except Exception:
                get_logger().exception("pet_sprite_dispose_failed")
        self._texts = pet_text()
        self._profile_revision = revision()
        self._profile_dirty = False
        form = self._pet_form
        if form is None:
            return
        winforms, _drawing = _load_winforms()
        previous_menu = form.ContextMenuStrip
        form.ContextMenuStrip = self._build_menu(winforms)
        if previous_menu is None:
            return
        try:
            previous_menu.Dispose()
        except Exception:
            get_logger().exception("pet_menu_dispose_failed")

    def _apply_size(self, size: int) -> None:
        next_size = normalize_pet_size(size)
        form = self._pet_form
        if form is None:
            self._size = next_size
            return
        if next_size == self._size:
            return
        old_window = self.window_size
        self._size = next_size
        new_window = self.window_size
        winforms, _drawing = _load_winforms()
        center_x = int(form.Left) + old_window // 2
        bottom = int(form.Top) + old_window
        next_x = center_x - new_window // 2
        next_y = bottom - new_window
        area = _work_area(winforms)
        if self._peek_side is not None:
            next_x, next_y = dock_origin(self._peek_side, next_y, new_window, area)
        else:
            next_x, next_y = clamp_origin(next_x, next_y, new_window, new_window, area)
        form.Width = new_window
        form.Height = new_window
        form.Left = next_x
        form.Top = next_y
        self._paint_frame()
        self._refresh_bubble()
        self._sync_bubble()
        self._persist_state()

    def _persist_state(self) -> None:
        form = self._pet_form
        x = int(form.Left) if form is not None else None
        y = int(form.Top) if form is not None else None
        save_pet_state(
            hidden=self._hidden,
            x=x,
            y=y,
            stroll_enabled=self._stroll_enabled,
            size=self._size,
            peek_side=self._peek_side,
        )

    def _dispose_bitmap(self, slot: str) -> None:
        bitmap = getattr(self, slot)
        setattr(self, slot, None)
        if bitmap is None:
            return
        try:
            bitmap.Dispose()
        except Exception:
            get_logger().exception("pet_bitmap_dispose_failed")

    def _perform_action(
        self,
        action: str,
        *,
        bubble: str | None = None,
        duration: float | None = 3.2,
        jump: bool = False,
        symbols: list[str] | None = None,
    ) -> None:
        now = time.monotonic()
        self._current_action = action
        self._action_started = now
        self._action_until = None if duration is None else now + duration
        self._eat_stage = 0
        if jump:
            self._jump_started = now
        if symbols:
            self._spawn_particles(symbols, count=4)
        if bubble:
            hold = 2.8 if duration is None else duration
            self._show_reaction(bubble, hold)
        if action == ACTION_SLEEP:
            self._sleep_bubble_until = now + SLEEP_BUBBLE_S

    def _show_reaction(self, text: str, duration: float) -> None:
        self._reaction = text
        self._reaction_until = time.monotonic() + duration

    def _spawn_particles(self, symbols: list[str], count: int = 3) -> None:
        now = time.monotonic()
        for index in range(count):
            symbol = symbols[index % len(symbols)]
            self._particles.append(
                _Particle(
                    symbol=symbol,
                    start=now + index * 0.12,
                    offset_x=random.uniform(-20.0, 20.0),
                    drift_x=random.uniform(-14.0, 14.0),
                    rise=random.uniform(24.0, 44.0),
                    duration=random.uniform(0.95, 1.4),
                )
            )

    def _trigger_petted(self) -> None:
        self._stop_walk()
        self._perform_action(
            ACTION_PETTED,
            bubble=random.choice(self._texts.petted_lines),
            duration=2.6,
            jump=True,
            symbols=["❤️", "✨", "💕"],
        )

    def _trigger_eat(self) -> None:
        self._stop_walk()
        self._perform_action(
            ACTION_EAT,
            bubble="啊呜~ 吃小蛋糕!",
            duration=5.2,
            symbols=["✨"],
        )

    def _trigger_stretch(self) -> None:
        self._perform_action(
            ACTION_STRETCH,
            bubble="哈啊~ 伸个大懒腰!",
            duration=2.4,
            symbols=["✨"],
        )

    def _trigger_spin(
        self,
        bubble: str | None = None,
        duration: float = 1.5,
        symbols: list[str] | None = None,
    ) -> None:
        self._stop_walk()
        self._perform_action(
            ACTION_SPIN,
            bubble=self._texts.spin if bubble is None else bubble,
            duration=duration,
            jump=True,
            symbols=symbols or ["✨", "⭐", "🎵"],
        )

    def _trigger_dance(self) -> None:
        self._stop_walk()
        self._perform_action(
            ACTION_DANCE,
            bubble="♪ 哒哒哒 跳支舞 ♪",
            duration=3.8,
            jump=True,
            symbols=["🎵", "🎶", "✨"],
        )

    def _trigger_sleep(self) -> None:
        self._stop_walk()
        self._perform_action(ACTION_SLEEP, bubble="困困的... 眯一会儿", duration=None)

    def _wake_if_sleeping(self) -> None:
        if self._current_action != ACTION_SLEEP:
            return
        self._perform_action(
            ACTION_HAPPY,
            bubble=self._texts.wake,
            duration=1.8,
            jump=True,
            symbols=["✨"],
        )

    def _toggle_stroll(self) -> None:
        self._stroll_enabled = not self._stroll_enabled
        if self._stroll_item is not None:
            self._stroll_item.Checked = self._stroll_enabled
        self._persist_state()
        if self._stroll_enabled:
            self._perform_action(
                ACTION_HAPPY,
                bubble="可以去桌面散步啦~",
                duration=2.0,
                jump=True,
            )
            return
        self._stop_walk()
        self._perform_action(ACTION_IDLE, bubble="好嘞，安静蹲守~", duration=2.0)

    def _advance_actions(self) -> None:
        now = time.monotonic()
        if self._action_until is not None and now >= self._action_until:
            self._current_action = ACTION_IDLE
            self._action_until = None
        if self._reaction is not None and now >= self._reaction_until:
            self._reaction = None
        if self._current_action == ACTION_SLEEP and now >= self._sleep_bubble_until:
            if self._reaction == "困困的... 眯一会儿":
                self._reaction = None
        self._advance_eat(now)
        cutoff = now - PARTICLE_LIFE_PAD
        self._particles = [
            particle
            for particle in self._particles
            if cutoff - particle.start <= particle.duration
        ]

    def _advance_eat(self, now: float) -> None:
        if self._current_action != ACTION_EAT:
            return
        elapsed = now - self._action_started
        if self._eat_stage < 1 and elapsed >= EAT_SPARK_S:
            self._eat_stage = 1
            self._spawn_particles(["✨", "·"], count=3)
        if self._eat_stage < 2 and elapsed >= EAT_CHEW_BUBBLE_S:
            self._eat_stage = 2
            self._show_reaction("嚼嚼嚼~ 真香!", 1.6)
            self._spawn_particles(["✨", "·"], count=3)
        if self._eat_stage < 3 and elapsed >= EAT_DONE_S:
            self._eat_stage = 3
            self._show_reaction("吃光光啦! 满足~", 1.5)
            self._jump_started = now
            self._spawn_particles(["❤️", "✨", "⭐"], count=4)

    def _refresh_bubble(self) -> None:
        sleeping = self._current_action == ACTION_SLEEP and not self._moved
        text = display_bubble(
            self._snapshot,
            reaction=self._reaction,
            dragging=self._moved,
            sleeping=sleeping,
        )
        if self._peek_tucked() and not self._moved:
            text = None
        if text == self._last_bubble and (text is None or self._bubble_bitmap is not None):
            return
        self._last_bubble = text
        self._paint_bubble(text)

    def _draw_shadow(self, graphics: Any, drawing: Any, action: str, frame: Any) -> None:
        if action == ACTION_SLEEP:
            brush = drawing.SolidBrush(drawing.Color.FromArgb(235, 255, 255, 255))
            graphics.FillEllipse(
                brush,
                self.window_size * 0.18,
                self.window_size - 18,
                self._size * 0.78,
                self._size * 0.17,
            )
            brush.Dispose()
            return
        alpha = 12 if self._moved else 38
        brush = drawing.SolidBrush(drawing.Color.FromArgb(alpha, 0, 0, 0))
        width = max(self._size * 0.36, self._size * 0.60 + frame.offset_y * 0.5)
        graphics.FillEllipse(
            brush,
            (self.window_size - width) / 2.0,
            self.window_size - 16,
            width,
            max(6.0, self._size * 0.085),
        )
        brush.Dispose()

    def _draw_sprite(self, graphics: Any, frame: Any, now: float) -> None:
        sprite = self._sprites.get(frame.sprite) or self._sprites.get(SPRITE_IDLE)
        if sprite is None:
            return
        land = land_factor(now - self._land_started)
        hover = HOVER_SCALE if self._hovered and not self._moved else 1.0
        scale_x = frame.scale_x * (1.0 + land * 0.20) * hover
        scale_y = frame.scale_y * (1.0 - land * 0.18) * hover
        spin = math.cos(math.radians(frame.spin_deg_y))
        facing = -1.0 if self._facing_left else 1.0
        jump = jump_offset(now - self._jump_started, float(self._size))
        tilt = self._drag_tilt if self._moved else frame.tilt_deg
        center_x = self.window_size / 2.0 + frame.offset_x
        feet_y = self.window_size - PET_PAD + frame.offset_y + jump
        state = graphics.Save()
        graphics.TranslateTransform(center_x, feet_y)
        graphics.RotateTransform(float(tilt))
        graphics.ScaleTransform(facing * scale_x * spin, scale_y)
        graphics.DrawImage(
            sprite,
            -self._size / 2.0,
            -float(self._size),
            float(self._size),
            float(self._size),
        )
        graphics.Restore(state)

    def _draw_peek_sprite(self, graphics: Any, frame: Any, now: float) -> None:
        sprite = self._sprites.get(frame.sprite) or self._sprites.get(SPRITE_IDLE)
        side = self._peek_side
        if sprite is None or side is None:
            return
        window = float(self.window_size)
        size = float(self._size)
        edge_x = window if side == PEEK_RIGHT else 0.0
        inward = -1.0 if side == PEEK_RIGHT else 1.0
        breath = math.sin(now * 1.8)
        state = graphics.Save()
        graphics.TranslateTransform(edge_x + inward * breath * PEEK_BREATH_PX, window / 2.0)
        graphics.RotateTransform(peek_rotation(side))
        graphics.ScaleTransform(1.0, 1.0 + breath * 0.02)
        graphics.DrawImage(
            sprite,
            -size / 2.0,
            -size * PEEK_HEAD_RATIO,
            size,
            size,
        )
        graphics.Restore(state)

    def _draw_overlays(
        self,
        graphics: Any,
        drawing: Any,
        action: str,
        now: float,
        elapsed: float,
    ) -> None:
        origin_x = self.window_size / 2.0
        origin_y = self.window_size - PET_PAD
        if action == ACTION_EAT:
            cake = cake_overlay(elapsed, float(self._size), facing_left=self._facing_left)
            if cake is not None:
                self._draw_overlay(graphics, drawing, cake, origin_x, origin_y)
        if action == ACTION_WALK:
            puff = walk_puff(now, float(self._size), facing_left=self._facing_left)
            self._draw_overlay(graphics, drawing, puff, origin_x, origin_y)
        if action == ACTION_SLEEP:
            for mark in sleep_marks(now, float(self._size)):
                self._draw_overlay(
                    graphics,
                    drawing,
                    mark,
                    origin_x,
                    origin_y,
                    color=(191, 99, 102, 241),
                )
        for particle in self._particles:
            overlay = particle_overlay(
                particle.symbol,
                now - particle.start,
                particle.duration,
                particle.offset_x,
                particle.drift_x,
                particle.rise,
                float(self._size),
            )
            if overlay is not None:
                self._draw_overlay(graphics, drawing, overlay, origin_x, origin_y)

    def _draw_overlay(
        self,
        graphics: Any,
        drawing: Any,
        overlay: Any,
        origin_x: float,
        origin_y: float,
        color: tuple[int, int, int, int] = (255, 29, 25, 20),
    ) -> None:
        if overlay.opacity <= 0.02 or overlay.scale <= 0.02:
            return
        alpha = max(0, min(255, int(overlay.opacity * color[0])))
        font = drawing.Font("Segoe UI Emoji", float(overlay.font_size) * overlay.scale)
        brush = drawing.SolidBrush(drawing.Color.FromArgb(alpha, color[1], color[2], color[3]))
        state = graphics.Save()
        graphics.TranslateTransform(origin_x + overlay.offset_x, origin_y + overlay.offset_y)
        graphics.RotateTransform(float(overlay.rotation))
        graphics.DrawString(overlay.text, font, brush, 0.0, 0.0)
        graphics.Restore(state)
        font.Dispose()
        brush.Dispose()

    def _track_rub(self, screen_x: int, screen_y: int) -> None:
        now = time.monotonic()
        previous = self._last_rub_point
        self._last_rub_point = (screen_x, screen_y)
        if previous is None:
            self._rub_window_started = now
            return
        if now - self._rub_window_started > RUB_WINDOW_S:
            self._rub_distance = 0.0
            self._rub_window_started = now
        step = math.hypot(screen_x - previous[0], screen_y - previous[1])
        self._rub_distance += step
        if self._rub_distance > RUB_DISTANCE and now - self._last_petted > RUB_COOLDOWN_S:
            self._last_petted = now
            self._rub_distance = 0.0
            self._trigger_petted()

    def _tick_behavior(self) -> None:
        if not self._can_act_alone():
            return
        if self._current_action == ACTION_SLEEP:
            if should_stretch_while_sleeping(random.randrange(100)):
                self._trigger_stretch()
            return
        if self._current_action != ACTION_IDLE:
            return
        choice = choose_idle_behavior(
            random.randrange(100),
            has_urgent=has_urgent_work(self._snapshot),
            dance_instead_of_spin=bool(random.randrange(2)),
        )
        if choice == BEHAVIOR_WALK:
            self._start_walk()
        elif choice == BEHAVIOR_EAT:
            self._trigger_eat()
        elif choice == BEHAVIOR_STRETCH:
            self._trigger_stretch()
        elif choice == BEHAVIOR_SLEEP:
            self._trigger_sleep()
        elif choice == BEHAVIOR_DANCE:
            self._trigger_dance()
        elif choice == BEHAVIOR_SPIN:
            self._trigger_spin()
        elif choice == BEHAVIOR_FLIP:
            self._facing_left = not self._facing_left

    def _can_act_alone(self) -> bool:
        return (
            self._stroll_enabled
            and not self._hidden
            and not self._hovered
            and not self._dragging
            and not self._card_open
            and not self._menu_open
            and not self._peek_tucked()
            and self._pet_form is not None
        )

    def _start_walk(self) -> None:
        form = self._pet_form
        if form is None:
            return
        winforms, _drawing = _load_winforms()
        area = _work_area(winforms)
        min_x = area[0] + STROLL_EDGE
        max_x = area[2] - self.window_size - STROLL_EDGE
        delta = random.uniform(60.0, 150.0) * (1.0 if random.randrange(2) else -1.0)
        target = stroll_target_x(float(form.Left), delta, float(min_x), float(max_x))
        if target is None:
            return
        self._facing_left = target < float(form.Left)
        self._perform_action(ACTION_WALK, duration=None)
        distance = abs(target - float(form.Left))
        self._stroll_start_x = int(form.Left)
        self._stroll_target_x = int(target)
        self._stroll_y = int(form.Top)
        self._stroll_steps = max(32, int(distance * 0.40))
        self._stroll_step = 0
        self._stop_timer(self._stroll_timer)
        self._stroll_timer = self._make_timer(winforms, STROLL_STEP_MS, self._on_stroll_step)

    def _on_stroll_step(self, _sender: object, _args: object) -> None:
        form = self._pet_form
        if form is None or not self._can_act_alone():
            self._stop_walk()
            return
        self._stroll_step += 1
        progress = self._stroll_step / float(self._stroll_steps)
        eased = smoothstep(progress)
        next_x = self._stroll_start_x + (self._stroll_target_x - self._stroll_start_x) * eased
        winforms, _drawing = _load_winforms()
        clamped_x, clamped_y = clamp_origin(
            int(next_x), self._stroll_y, self.window_size, self.window_size, _work_area(winforms)
        )
        form.Left = clamped_x
        form.Top = clamped_y
        self._sync_bubble()
        if self._stroll_step >= self._stroll_steps:
            self._stop_walk()
            self._persist_state()

    def _stop_walk(self) -> None:
        self._stop_timer(self._stroll_timer)
        self._stroll_timer = None
        if self._current_action == ACTION_WALK:
            self._current_action = ACTION_IDLE
            self._action_until = None

    def _peek_tucked(self) -> bool:
        """贴边探头且尚未滑出全身。"""
        return self._peek_side is not None and not self._peek_revealed

    def _place_peek(self, *, revealed: bool) -> None:
        form = self._pet_form
        side = self._peek_side
        if form is None or side is None:
            return
        winforms, _drawing = _load_winforms()
        area = _work_area(winforms)
        window = self.window_size
        y = int(form.Top)
        x, y = dock_origin(side, y, window, area)
        # 先铺上可点击底色再移动，避免滑出途中透明像素把鼠标漏出去。
        self._peek_revealed = revealed
        self._facing_left = side == PEEK_RIGHT
        self._paint_frame()
        form.Left = x
        form.Top = y
        self._paint_frame()
        self._sync_bubble()

    def _recenter_winforms(self) -> None:
        form = self._pet_form
        if form is None:
            return
        if self._hidden:
            self._apply_hidden(False)
        self._stop_walk()
        self._peek_side = None
        self._peek_revealed = False
        winforms, _drawing = _load_winforms()
        x, y = center_origin(self.window_size, _work_area(winforms))
        form.Left = x
        form.Top = y
        self._paint_frame()
        self._refresh_bubble()
        self._sync_bubble()
        self._persist_state()

    def _reveal_peek(self) -> None:
        if self._peek_side is None:
            return
        self._place_peek(revealed=True)

    def _tuck_peek_if_idle(self) -> None:
        if self._peek_side is None:
            return
        if self._dragging or self._hovered or self._card_open or self._menu_open:
            return
        self._place_peek(revealed=False)

    def _settle_after_drag(self) -> None:
        form = self._pet_form
        if form is None:
            return
        winforms, _drawing = _load_winforms()
        area = _work_area(winforms)
        window = self.window_size
        side = peek_side(int(form.Left), window, area)
        if side is None:
            self._peek_side = None
            self._peek_revealed = False
            x, y = clamp_origin(int(form.Left), int(form.Top), window, window, area)
            form.Left = x
            form.Top = y
            self._paint_frame()
            return
        self._peek_side = side
        self._place_peek(revealed=False)

    def _set_menu_open(self, opened: bool) -> None:
        self._menu_open = opened
        if opened:
            self._stop_walk()
            self._reveal_peek()
            return
        self._tuck_peek_if_idle()

    def _behavior_delay_ms(self) -> int:
        return int(random.uniform(BEHAVIOR_MIN_S, BEHAVIOR_MAX_S) * 1000)

    def _make_timer(
        self,
        winforms: Any,
        interval: int,
        handler: Callable[[object, object], None],
        *,
        once: bool = False,
    ) -> Any:
        timer = winforms.Timer()
        timer.Interval = max(1, int(interval))
        if once:
            def on_once(sender: object, args: object) -> None:
                timer.Stop()
                handler(sender, args)

            timer.Tick += on_once
        else:
            timer.Tick += handler
        timer.Start()
        return timer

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


def _drop_has_content(args: Any, winforms: Any) -> bool:
    """拖入的数据里是否带文件或文字。"""
    data = getattr(args, "Data", None)
    if data is None:
        return False
    formats = winforms.DataFormats
    try:
        return bool(
            data.GetDataPresent(formats.FileDrop) or data.GetDataPresent(formats.UnicodeText)
        )
    except Exception:
        get_logger().exception("pet_drop_inspect_failed")
        return False


def _drop_content(args: Any, winforms: Any) -> tuple[str, list[str]]:
    """取出拖入的文件路径和文字；有文件时以文件为准。"""
    data = getattr(args, "Data", None)
    if data is None:
        return "", []
    formats = winforms.DataFormats
    try:
        if data.GetDataPresent(formats.FileDrop):
            files = data.GetData(formats.FileDrop) or []
            return "", [str(item) for item in files]
        if data.GetDataPresent(formats.UnicodeText):
            return str(data.GetData(formats.UnicodeText) or ""), []
    except Exception:
        get_logger().exception("pet_drop_read_failed")
    return "", []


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
        packed = _premultiply_bgra(source, stride, width, height)
        ctypes.memmove(bits.value, packed, width * height * 4)
    finally:
        bitmap.UnlockBits(locked)


def _premultiply_bgra(source: bytes, stride: int, width: int, height: int) -> bytes:
    """把 GDI+ 位图行打包成预乘 alpha 的 BGRA 字节。"""
    row_bytes = width * 4
    out = bytearray(row_bytes * height)
    for row in range(height):
        src = row * stride
        dest = row * row_bytes
        for col in range(width):
            alpha = source[src + 3]
            out[dest] = source[src] * alpha // 255
            out[dest + 1] = source[src + 1] * alpha // 255
            out[dest + 2] = source[src + 2] * alpha // 255
            out[dest + 3] = alpha
            src += 4
            dest += 4
    return bytes(out)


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


def _bitmap_from_path(drawing: Any, path: Path) -> Any | None:
    """读取图片并复制一份位图，随即释放原图，避免锁住文件。"""
    if not path.is_file():
        return None
    source: Any = None
    try:
        source = drawing.Bitmap(str(path))
        return drawing.Bitmap(source)
    except Exception:
        get_logger().exception("pet_sprite_load_failed path=%s", path)
        return None
    finally:
        if source is not None:
            try:
                source.Dispose()
            except Exception:
                get_logger().exception("pet_sprite_dispose_failed")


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
