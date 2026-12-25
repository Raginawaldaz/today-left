"""今日卡片快速输入的标记解析：优先级、截止日期和项目名。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from app.core.schemas import Priority

PRIORITY_MARK = "!"
DUE_MARK = "#"
PROJECT_MARK = "@"
FULLWIDTH_MARKS = str.maketrans({"！": PRIORITY_MARK, "＃": DUE_MARK, "＠": PROJECT_MARK})
PRIORITY_WORDS: dict[str, Priority] = {
    "高": "high",
    "中": "medium",
    "低": "low",
    "high": "high",
    "medium": "medium",
    "low": "low",
}
DUE_TODAY_WORDS = frozenset({"今天", "today"})
DUE_TOMORROW_WORDS = frozenset({"明天", "tomorrow"})
DUE_NONE_WORDS = frozenset({"无", "none"})
DUE_DATE_LENGTH = 10
PROJECT_NAME_MAX = 80


@dataclass(frozen=True)
class QuickEntry:
    """解析结果：清理后的标题，以及标记给出的优先级、日期和项目。"""

    title: str
    priority: Priority
    due_date: date | None
    clear_due: bool
    project_name: str


def _parse_due(word: str, today: date) -> tuple[bool, date | None]:
    """识别日期标记，返回是否命中和对应日期；#无 命中时日期为 None。"""
    lowered = word.lower()
    if lowered in DUE_TODAY_WORDS:
        return True, today
    if lowered in DUE_TOMORROW_WORDS:
        return True, today + timedelta(days=1)
    if lowered in DUE_NONE_WORDS:
        return True, None
    if len(word) != DUE_DATE_LENGTH:
        return False, None
    try:
        return True, date.fromisoformat(word)
    except ValueError:
        return False, None


def _apply_token(
    token: str,
    today: date,
    priority: Priority,
    due: tuple[bool, date | None],
    project: str,
) -> tuple[bool, Priority, tuple[bool, date | None], str]:
    """尝试把一个词当作标记；不是标记时第一项返回 False。"""
    mark, word = token[:1], token[1:]
    if not word:
        return False, priority, due, project
    if mark == PRIORITY_MARK and word.lower() in PRIORITY_WORDS:
        return True, PRIORITY_WORDS[word.lower()], due, project
    if mark == DUE_MARK:
        matched, parsed = _parse_due(word, today)
        if matched:
            return True, priority, (True, parsed), project
    if mark == PROJECT_MARK and len(word) <= PROJECT_NAME_MAX:
        return True, priority, due, word
    return False, priority, due, project


def parse_quick_line(line: str, today: date) -> QuickEntry:
    """解析一行快速输入；没有任何标记时标题保持原样。

    Args:
        line: 输入的第一行。
        today: 换算 #今天、#明天 所用的日期。

    Returns:
        清理后的标题和识别出的优先级、日期、项目名。
    """
    original = str(line or "").strip()
    priority: Priority = "medium"
    due: tuple[bool, date | None] = (False, None)
    project = ""
    kept: list[str] = []
    matched_any = False
    for raw in original.split():
        token = raw.translate(FULLWIDTH_MARKS)
        matched, priority, due, project = _apply_token(token, today, priority, due, project)
        if matched:
            matched_any = True
        else:
            kept.append(raw)
    title = " ".join(kept) if matched_any else original
    due_set, due_date = due
    return QuickEntry(
        title=title,
        priority=priority,
        due_date=due_date,
        clear_due=due_set and due_date is None,
        project_name=project,
    )
