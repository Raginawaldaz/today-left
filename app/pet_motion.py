"""桌宠动作计算：按任务状态和经过时间给出表情、变形和自主行为，不含窗口绘制。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

ACTION_IDLE = "idle"
ACTION_DRAFT = "draft"
ACTION_URGENT = "urgent"
ACTION_HAPPY = "happy"
ACTION_SLEEP = "sleep"
ACTION_EAT = "eat"
ACTION_WALK = "walk"
ACTION_CARRY = "carry"
ACTION_STRETCH = "stretch"
ACTION_SPIN = "spin"
ACTION_DANCE = "dance"
ACTION_PETTED = "petted"

SPRITE_IDLE = "sheep_idle"
SPRITE_HAPPY = "sheep_happy"
SPRITE_URGENT = "sheep_urgent"
SPRITE_DRAFT = "sheep_draft"

JUMP_DURATION = 0.48
LAND_DURATION = 0.42
HOVER_SCALE = 1.04
STRETCH_DURATION = 2.2
SPIN_DURATION = 0.72
EAT_CHEW_UNTIL = 3.7
STROLL_MIN_DELTA = 22.0
BEHAVIOR_WALK = "walk"
BEHAVIOR_EAT = "eat"
BEHAVIOR_STRETCH = "stretch"
BEHAVIOR_SLEEP = "sleep"
BEHAVIOR_DANCE = "dance"
BEHAVIOR_SPIN = "spin"
BEHAVIOR_FLIP = "flip"

_SPRITE_BY_SHORT = {
    "idle": SPRITE_IDLE,
    "happy": SPRITE_HAPPY,
    "urgent": SPRITE_URGENT,
    "draft": SPRITE_DRAFT,
}


@dataclass(frozen=True)
class MotionFrame:
    """一帧动作：表情文件名和相对站立姿势的变形。"""

    sprite: str
    offset_x: float = 0.0
    offset_y: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    tilt_deg: float = 0.0
    spin_deg_y: float = 0.0


@dataclass(frozen=True)
class OverlaySprite:
    """叠在小羊旁边的蛋糕、尘土、睡眠字或粒子。"""

    text: str
    offset_x: float
    offset_y: float
    scale: float = 1.0
    rotation: float = 0.0
    opacity: float = 1.0
    font_size: float = 12.0


def sprite_file(short_name: str) -> str:
    """把动作里的短表情名转成静态图文件名（不含扩展名）。"""
    return _SPRITE_BY_SHORT.get(short_name, SPRITE_IDLE)


def baseline_action(snapshot: dict[str, Any]) -> str:
    """按登录状态和今日进度给出待机动作。"""
    if not snapshot.get("logged_in"):
        return ACTION_IDLE
    counts = snapshot.get("counts") or {}
    if int(counts.get("overdue") or 0) > 0:
        return ACTION_URGENT
    remaining = int(counts.get("remaining") or 0)
    done_today = int(counts.get("done_today") or 0)
    if remaining == 0 and done_today > 0:
        return ACTION_HAPPY
    if int(counts.get("drafts") or 0) > 0:
        return ACTION_DRAFT
    return ACTION_IDLE


def effective_action(
    snapshot: dict[str, Any],
    *,
    current_action: str,
    dragging: bool,
) -> str:
    """拖拽优先显示提起姿势，否则用进行中的动作，再否则用任务待机动作。"""
    if dragging:
        return ACTION_CARRY
    if current_action != ACTION_IDLE:
        return current_action
    return baseline_action(snapshot)


def jump_offset(elapsed: float, size: float) -> float:
    """跳跃冲量在持续时间内给出向上位移。"""
    if elapsed < 0.0 or elapsed >= JUMP_DURATION:
        return 0.0
    return -abs(math.sin(elapsed * math.pi / JUMP_DURATION)) * (size * 0.16)


def land_factor(elapsed: float) -> float:
    """落地后的挤压回弹系数；超时后为 0。"""
    if elapsed < 0.0 or elapsed >= LAND_DURATION:
        return 0.0
    return math.exp(-elapsed * 8.0) * math.sin(elapsed * 22.0)


def motion_frame(
    action: str,
    now: float,
    elapsed: float,
    size: float,
    *,
    drag_tilt: float = 0.0,
) -> MotionFrame:
    """按动作计算当前帧的表情和变形。"""
    scale_unit = size / 100.0
    if action == ACTION_IDLE:
        return _idle_frame(now, scale_unit)
    if action == ACTION_DRAFT:
        return _draft_frame(now, scale_unit)
    if action == ACTION_URGENT:
        return _urgent_frame(now, scale_unit)
    if action == ACTION_HAPPY:
        return _happy_frame(now, scale_unit)
    if action == ACTION_PETTED:
        return _petted_frame(now, scale_unit)
    if action == ACTION_EAT:
        return _eat_frame(now, elapsed, scale_unit)
    if action == ACTION_SLEEP:
        return _sleep_frame(now, scale_unit)
    if action == ACTION_WALK:
        return _walk_frame(now, scale_unit)
    if action == ACTION_CARRY:
        return MotionFrame(SPRITE_DRAFT, offset_y=-4.0, scale_x=0.95, scale_y=1.06, tilt_deg=drag_tilt)
    if action == ACTION_STRETCH:
        return _stretch_frame(elapsed, scale_unit)
    if action == ACTION_SPIN:
        return _spin_frame(elapsed, scale_unit)
    if action == ACTION_DANCE:
        return _dance_frame(now, scale_unit)
    return _idle_frame(now, scale_unit)


def cake_overlay(elapsed: float, size: float, *, facing_left: bool) -> OverlaySprite | None:
    """吃蛋糕时的三段位移；结束后返回 None。"""
    direction = -1.0 if facing_left else 1.0
    mouth_x = direction * size * 0.05
    mouth_y = -size * 0.42
    font_size = size * 0.26
    if elapsed < 0.7:
        t = elapsed / 0.7
        eased = 1.0 - (1.0 - t) ** 3
        return OverlaySprite(
            "🍰",
            direction * size * 0.26 * (1.0 - eased) + mouth_x * eased,
            -size * 0.16 * (1.0 - eased) + mouth_y * eased,
            scale=1.0,
            rotation=direction * (1.0 - eased) * 18.0,
            font_size=font_size,
        )
    if elapsed < 1.8:
        local = elapsed - 0.7
        return OverlaySprite(
            "🍰",
            mouth_x,
            mouth_y + math.sin(local * 14.0) * 2.0,
            scale=0.72,
            rotation=math.sin(local * 10.0) * 8.0,
            font_size=font_size,
        )
    if elapsed < 2.9:
        local = elapsed - 1.8
        return OverlaySprite(
            "🍰",
            mouth_x,
            mouth_y + math.sin(local * 16.0) * 2.0,
            scale=0.44,
            rotation=math.sin(local * 12.0) * 10.0,
            font_size=font_size,
        )
    if elapsed < 3.6:
        t = (elapsed - 2.9) / 0.7
        return OverlaySprite(
            "🍰",
            mouth_x,
            mouth_y - t * 4.0,
            scale=max(0.0, 0.44 * (1.0 - t)),
            opacity=1.0 - t,
            font_size=font_size,
        )
    return None


def walk_puff(now: float, size: float, *, facing_left: bool) -> OverlaySprite:
    """散步时跟在身后的尘土。"""
    phase = (now * 2.6) % 1.0
    direction = 1.0 if facing_left else -1.0
    return OverlaySprite(
        "💨",
        direction * size * 0.34 + phase * (10.0 if facing_left else -10.0),
        -8.0 - phase * 4.0,
        opacity=1.0 - phase,
        font_size=max(9.0, size * 0.12),
    )


def sleep_marks(now: float, size: float) -> list[OverlaySprite]:
    """打盹时向上飘的 Zzz。"""
    marks: list[OverlaySprite] = []
    for idx in range(3):
        phase = ((now * 0.48) + idx * 0.33) % 1.0
        marks.append(
            OverlaySprite(
                "Z" if idx == 0 else "z",
                size * 0.24 + phase * 10.0,
                -size * 0.68 - phase * (size * 0.24),
                opacity=math.sin(phase * math.pi),
                font_size=(max(10.0, size * 0.13) if idx == 0 else max(8.0, size * 0.10)),
            )
        )
    return marks


def particle_overlay(
    symbol: str,
    elapsed: float,
    duration: float,
    offset_x: float,
    drift_x: float,
    rise: float,
    size: float,
) -> OverlaySprite | None:
    """单颗粒子在生命周期内的位置；未开始或已结束返回 None。"""
    if elapsed < 0.0 or elapsed > duration or duration <= 0.0:
        return None
    progress = elapsed / duration
    return OverlaySprite(
        symbol,
        offset_x + drift_x * progress,
        -size * 0.65 - rise * progress,
        scale=0.75 + math.sin(progress * math.pi) * 0.4,
        opacity=1.0 - progress**1.6,
        font_size=max(10.0, size * 0.15),
    )


def choose_idle_behavior(roll: int, *, has_urgent: bool, dance_instead_of_spin: bool) -> str:
    """空闲时按与 macOS 相同的权重选择下一项自主行为。"""
    if roll < 30:
        return BEHAVIOR_WALK
    if roll < 50:
        return BEHAVIOR_EAT
    if roll < 66:
        return BEHAVIOR_STRETCH
    if roll < 80 and not has_urgent:
        return BEHAVIOR_SLEEP
    if roll < 92:
        return BEHAVIOR_DANCE if dance_instead_of_spin else BEHAVIOR_SPIN
    return BEHAVIOR_FLIP


def should_stretch_while_sleeping(roll: int) -> bool:
    """打盹中的一次行为心跳是否改为伸懒腰。"""
    return roll < 22


def stroll_target_x(cur_x: float, delta: float, min_x: float, max_x: float) -> float | None:
    """计算散步落点；贴边或路程太短时返回 None。"""
    target = cur_x + delta
    if target < min_x:
        target = min(max_x, cur_x + abs(delta))
    if target > max_x:
        target = max(min_x, cur_x - abs(delta))
    if abs(target - cur_x) < STROLL_MIN_DELTA:
        return None
    return target


def smoothstep(progress: float) -> float:
    """把 0–1 进度收成先慢后快再慢的步进。"""
    t = min(1.0, max(0.0, progress))
    return t * t * (3.0 - 2.0 * t)


def has_urgent_work(snapshot: dict[str, Any]) -> bool:
    """有逾期或草稿时，自主行为里不安排打盹。"""
    counts = snapshot.get("counts") or {}
    return int(counts.get("overdue") or 0) > 0 or int(counts.get("drafts") or 0) > 0


def _idle_frame(now: float, scale_unit: float) -> MotionFrame:
    breath = math.sin(now * 1.8)
    return MotionFrame(
        SPRITE_IDLE,
        offset_y=breath * 1.0 * scale_unit,
        scale_x=1.0 - breath * 0.014,
        scale_y=1.0 + breath * 0.022,
        tilt_deg=math.sin(now * 0.9) * 1.2,
    )


def _draft_frame(now: float, scale_unit: float) -> MotionFrame:
    cycle = now % 4.5
    hop = -abs(math.sin(cycle * math.pi / 0.3)) * 4.5 * scale_unit if cycle < 0.6 else 0.0
    return MotionFrame(
        SPRITE_DRAFT,
        offset_y=hop,
        scale_x=1.0 - math.sin(now * 2.4) * 0.012,
        scale_y=1.0 + math.sin(now * 2.4) * 0.02,
        tilt_deg=math.sin(now * 1.7) * 2.5,
    )


def _urgent_frame(now: float, scale_unit: float) -> MotionFrame:
    cycle = now % 3.4
    hop = -abs(math.sin(cycle * math.pi / 0.325)) * 7.5 * scale_unit if cycle < 0.65 else 0.0
    shake = math.sin(cycle * 28.0) * 4.5 if cycle < 0.65 else math.sin(now * 2.0) * 1.4
    squash = hop < -2.0
    return MotionFrame(
        SPRITE_URGENT,
        offset_y=hop,
        scale_x=1.0 + (-0.04 if squash else 0.02),
        scale_y=1.0 + (0.05 if squash else -0.01),
        tilt_deg=shake,
    )


def _happy_frame(now: float, scale_unit: float) -> MotionFrame:
    bounce = abs(math.sin(now * 5.2))
    return MotionFrame(
        SPRITE_HAPPY,
        offset_y=-bounce * 6.5 * scale_unit,
        scale_x=1.0 - bounce * 0.03,
        scale_y=1.0 + bounce * 0.05,
        tilt_deg=math.sin(now * 5.2) * 4.2,
    )


def _petted_frame(now: float, scale_unit: float) -> MotionFrame:
    wiggle = math.sin(now * 14.0)
    return MotionFrame(
        SPRITE_HAPPY,
        offset_y=-abs(wiggle) * 4.0 * scale_unit,
        scale_x=1.04 + math.sin(now * 9.0) * 0.04,
        scale_y=0.96 - math.sin(now * 9.0) * 0.03,
        tilt_deg=wiggle * 7.0,
    )


def _eat_frame(now: float, elapsed: float, scale_unit: float) -> MotionFrame:
    if elapsed >= EAT_CHEW_UNTIL:
        bounce = abs(math.sin(now * 6.5))
        return MotionFrame(
            SPRITE_HAPPY,
            offset_y=-bounce * 7.0 * scale_unit,
            scale_x=1.0 - bounce * 0.03,
            scale_y=1.0 + bounce * 0.05,
            tilt_deg=math.sin(now * 6.5) * 5.0,
        )
    chew = abs(math.sin(now * 10.5))
    return MotionFrame(
        SPRITE_URGENT,
        offset_y=-chew * 1.8 * scale_unit,
        scale_x=1.02 + chew * 0.05,
        scale_y=0.98 - chew * 0.04,
        tilt_deg=math.sin(now * 5.25) * 4.0,
    )


def _sleep_frame(now: float, scale_unit: float) -> MotionFrame:
    deep = math.sin(now * 1.15)
    return MotionFrame(
        SPRITE_IDLE,
        offset_y=3.0 * scale_unit + deep * 1.0,
        scale_x=1.06 + deep * 0.025,
        scale_y=0.90 + deep * 0.03,
        tilt_deg=-6.0 + deep * 1.2,
    )


def _walk_frame(now: float, scale_unit: float) -> MotionFrame:
    stride = abs(math.sin(now * 10.5))
    sprite = SPRITE_HAPPY if stride > 0.45 else SPRITE_DRAFT
    return MotionFrame(
        sprite,
        offset_y=-stride * 8.0 * scale_unit,
        scale_x=1.0 - stride * 0.04,
        scale_y=1.0 + stride * 0.06,
        tilt_deg=math.sin(now * 10.5) * 6.0,
    )


def _stretch_frame(elapsed: float, scale_unit: float) -> MotionFrame:
    progress = min(1.0, elapsed / STRETCH_DURATION)
    if progress < 0.25:
        amount = progress / 0.25
        scale_x = 1.0 + amount * 0.14
        scale_y = 1.0 - amount * 0.12
        tilt = -4.0 * amount
    elif progress < 0.72:
        amount = math.sin(((progress - 0.25) / 0.47) * math.pi)
        scale_x = 1.0 - amount * 0.12
        scale_y = 1.0 + amount * 0.16
        tilt = 5.0 * amount
    else:
        amount = (progress - 0.72) / 0.28
        scale_x = 1.0 + math.sin(amount * math.pi) * 0.06
        scale_y = 1.0 - math.sin(amount * math.pi) * 0.05
        tilt = 0.0
    sprite = SPRITE_HAPPY if 0.25 < progress < 0.75 else SPRITE_IDLE
    offset_y = -(scale_y - 1.0) * 10.0 * scale_unit if scale_y > 1.0 else 0.0
    return MotionFrame(sprite, offset_y=offset_y, scale_x=scale_x, scale_y=scale_y, tilt_deg=tilt)


def _spin_frame(elapsed: float, scale_unit: float) -> MotionFrame:
    progress = min(1.0, elapsed / SPIN_DURATION)
    if progress < 0.5:
        eased = 2.0 * progress * progress
    else:
        eased = 1.0 - ((-2.0 * progress + 2.0) ** 2) / 2.0
    return MotionFrame(
        SPRITE_HAPPY,
        offset_y=-math.sin(progress * math.pi) * 12.0 * scale_unit,
        scale_y=1.04,
        spin_deg_y=eased * 360.0,
    )


def _dance_frame(now: float, scale_unit: float) -> MotionFrame:
    beat = math.sin(now * 7.5)
    hop = abs(beat)
    sprite = SPRITE_HAPPY if beat > 0.0 else SPRITE_DRAFT
    return MotionFrame(
        sprite,
        offset_x=beat * 5.0 * scale_unit,
        offset_y=-hop * 7.0 * scale_unit,
        scale_x=1.0 - hop * 0.03,
        scale_y=1.0 + hop * 0.05,
        tilt_deg=beat * 10.0,
    )
