"""今日卡片快速输入标记的解析。"""

from __future__ import annotations

from datetime import date

from app.pet.quick_syntax import parse_quick_line

TODAY = date(2026, 12, 25)


def test_plain_text_is_kept_as_is() -> None:
    entry = parse_quick_line("  买  牛奶  ", TODAY)
    assert entry.title == "买  牛奶"
    assert entry.priority == "medium"
    assert entry.due_date is None
    assert entry.clear_due is False
    assert entry.project_name == ""


def test_priority_words_in_chinese_and_english() -> None:
    assert parse_quick_line("交周报 !高", TODAY).priority == "high"
    assert parse_quick_line("交周报 !中", TODAY).priority == "medium"
    assert parse_quick_line("交周报 !低", TODAY).priority == "low"
    assert parse_quick_line("交周报 !HIGH", TODAY).priority == "high"
    assert parse_quick_line("交周报 !low", TODAY).title == "交周报"


def test_due_words_and_iso_date() -> None:
    assert parse_quick_line("交周报 #今天", TODAY).due_date == TODAY
    assert parse_quick_line("交周报 #tomorrow", TODAY).due_date == date(2026, 12, 26)
    assert parse_quick_line("交周报 #2026-12-31", TODAY).due_date == date(2026, 12, 31)
    none_entry = parse_quick_line("交周报 #无", TODAY)
    assert none_entry.due_date is None
    assert none_entry.clear_due is True


def test_project_mark_takes_name() -> None:
    entry = parse_quick_line("交周报 @周会", TODAY)
    assert entry.project_name == "周会"
    assert entry.title == "交周报"


def test_fullwidth_marks_work_like_halfwidth() -> None:
    entry = parse_quick_line("交周报 ！高 ＃明天 ＠周会", TODAY)
    assert entry.title == "交周报"
    assert entry.priority == "high"
    assert entry.due_date == date(2026, 12, 26)
    assert entry.project_name == "周会"


def test_last_mark_of_same_kind_wins() -> None:
    entry = parse_quick_line("交周报 !高 !低 #今天 #明天 @甲 @乙", TODAY)
    assert entry.priority == "low"
    assert entry.due_date == date(2026, 12, 26)
    assert entry.project_name == "乙"


def test_unknown_marks_stay_in_title() -> None:
    entry = parse_quick_line("交周报 !急 #2026-13-40 # 邮箱@我", TODAY)
    assert entry.title == "交周报 !急 #2026-13-40 # 邮箱@我"
    assert entry.priority == "medium"
    assert entry.clear_due is False


def test_overlong_project_name_stays_in_title() -> None:
    mark = "@" + "项" * 81
    entry = parse_quick_line(f"交周报 {mark}", TODAY)
    assert entry.project_name == ""
    assert entry.title == f"交周报 {mark}"


def test_marks_only_leave_empty_title() -> None:
    entry = parse_quick_line("!高 #明天", TODAY)
    assert entry.title == ""
    assert entry.priority == "high"
