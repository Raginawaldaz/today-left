"""桌宠动作基线、关键帧、自主行为抽样和散步落点。"""

from __future__ import annotations

from app.pet.motion import (
    ACTION_CARRY,
    ACTION_DRAFT,
    ACTION_HAPPY,
    ACTION_IDLE,
    ACTION_SLEEP,
    ACTION_URGENT,
    ACTION_WALK,
    BEHAVIOR_EAT,
    BEHAVIOR_FLIP,
    BEHAVIOR_SLEEP,
    BEHAVIOR_SPIN,
    BEHAVIOR_WALK,
    SPRITE_DRAFT,
    SPRITE_HAPPY,
    SPRITE_IDLE,
    SPRITE_URGENT,
    baseline_action,
    cake_overlay,
    choose_idle_behavior,
    effective_action,
    jump_offset,
    motion_frame,
    should_stretch_while_sleeping,
    sleep_marks,
    stroll_target_x,
)


def test_baseline_follows_task_counts() -> None:
    logged_out = {"logged_in": False}
    overdue = {"logged_in": True, "counts": {"overdue": 1, "remaining": 1, "done_today": 0}}
    draft = {"logged_in": True, "counts": {"overdue": 0, "remaining": 2, "drafts": 1}}
    cleared = {"logged_in": True, "counts": {"overdue": 0, "remaining": 0, "done_today": 2}}
    idle = {"logged_in": True, "counts": {"overdue": 0, "remaining": 2, "done_today": 0}}
    assert baseline_action(logged_out) == ACTION_IDLE
    assert baseline_action(overdue) == ACTION_URGENT
    assert baseline_action(draft) == ACTION_DRAFT
    assert baseline_action(cleared) == ACTION_HAPPY
    assert baseline_action(idle) == ACTION_IDLE


def test_effective_action_prefers_drag_then_current() -> None:
    idle = {"logged_in": True, "counts": {"overdue": 0, "remaining": 2, "done_today": 0}}
    overdue = {"logged_in": True, "counts": {"overdue": 1, "remaining": 1, "done_today": 0}}
    assert effective_action(idle, current_action=ACTION_SLEEP, dragging=True) == ACTION_CARRY
    assert effective_action(overdue, current_action=ACTION_WALK, dragging=False) == ACTION_WALK
    assert effective_action(overdue, current_action=ACTION_IDLE, dragging=False) == ACTION_URGENT


def test_idle_motion_breathes() -> None:
    still = motion_frame(ACTION_IDLE, 0.0, 0.0, 84.0)
    later = motion_frame(ACTION_IDLE, 0.8, 0.8, 84.0)
    assert still.sprite == SPRITE_IDLE
    assert later.sprite == SPRITE_IDLE
    assert still.scale_y != later.scale_y or still.offset_y != later.offset_y


def test_urgent_and_happy_use_matching_sprites() -> None:
    urgent = motion_frame(ACTION_URGENT, 0.1, 0.1, 84.0)
    happy = motion_frame(ACTION_HAPPY, 0.2, 0.2, 84.0)
    carry = motion_frame(ACTION_CARRY, 0.0, 0.0, 84.0, drag_tilt=8.0)
    assert urgent.sprite == SPRITE_URGENT
    assert happy.sprite == SPRITE_HAPPY
    assert carry.sprite == SPRITE_DRAFT
    assert carry.tilt_deg == 8.0


def test_walk_alternates_sprites_by_stride() -> None:
    low = motion_frame(ACTION_WALK, 0.0, 0.0, 84.0)
    high = motion_frame(ACTION_WALK, 0.15, 0.15, 84.0)
    assert {low.sprite, high.sprite} <= {SPRITE_HAPPY, SPRITE_DRAFT}


def test_jump_offset_only_during_impulse() -> None:
    assert jump_offset(-0.1, 84.0) == 0.0
    assert jump_offset(0.24, 84.0) < 0.0
    assert jump_offset(0.5, 84.0) == 0.0


def test_cake_and_sleep_overlays() -> None:
    cake = cake_overlay(0.2, 84.0, facing_left=False)
    gone = cake_overlay(4.0, 84.0, facing_left=False)
    marks = sleep_marks(0.3, 84.0)
    assert cake is not None
    assert cake.text == "🍰"
    assert gone is None
    assert [mark.text for mark in marks] == ["Z", "z", "z"]


def test_idle_behavior_weights_and_sleep_stretch() -> None:
    assert choose_idle_behavior(0, has_urgent=False, dance_instead_of_spin=True) == BEHAVIOR_WALK
    assert choose_idle_behavior(30, has_urgent=False, dance_instead_of_spin=True) == BEHAVIOR_EAT
    assert choose_idle_behavior(66, has_urgent=True, dance_instead_of_spin=False) == BEHAVIOR_SPIN
    assert choose_idle_behavior(66, has_urgent=False, dance_instead_of_spin=False) == BEHAVIOR_SLEEP
    assert choose_idle_behavior(92, has_urgent=False, dance_instead_of_spin=True) == BEHAVIOR_FLIP
    assert should_stretch_while_sleeping(21) is True
    assert should_stretch_while_sleeping(22) is False


def test_stroll_target_stays_inside_work_area() -> None:
    target = stroll_target_x(100.0, 80.0, 6.0, 1800.0)
    bounced = stroll_target_x(10.0, -80.0, 6.0, 1800.0)
    too_short = stroll_target_x(10.0, -2.0, 6.0, 20.0)
    assert target == 180.0
    assert bounced is not None
    assert 6.0 <= bounced <= 1800.0
    assert too_short is None
