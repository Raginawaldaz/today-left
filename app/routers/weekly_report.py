"""周报日期查询、提示词保存与纯文本生成。"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query

from app.core import db
from app.core.schemas import (
    UnassignedFolderOut,
    UnassignedFolderUpdate,
    WeeklyReportDatesOut,
    WeeklyReportGenerateOut,
    WeeklyReportGenerateRequest,
    WeeklyReportPromptOut,
    WeeklyReportPromptUpdate,
    WeeklyReportTasksOut,
    WeeklyReportTasksRequest,
)
from app.core.settings import public_settings
from app.routers.projects import bind_folder_path
from app.services.doc_text import ContentBudget, is_readable
from app.services.llm import LLMError, format_plain_report, generate_weekly_report
from app.services.weekly_folders import (
    attach_task_file_contents,
    collect_date_counts,
    folders_for_dates,
    load_selected_commits,
    load_selected_files,
)

router = APIRouter(tags=["weekly-report"])
GIT_DATE_LOOKBACK_DAYS = 366
MODE_AI = "ai"


def _date_texts(dates: list) -> list[str]:
    return [item.isoformat() for item in dates]


def _maybe_save_prompt(prompt: str) -> str:
    saved = db.load_weekly_report_prompt()
    if prompt != saved:
        return db.save_weekly_report_prompt(prompt)
    return saved


def _iter_days(start: date, end: date) -> list[str]:
    days: list[str] = []
    current = start
    while current <= end and len(days) < GIT_DATE_LOOKBACK_DAYS:
        days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _git_window(start: date | None, end: date | None) -> list[str]:
    today = db.local_today()
    if start is None and end is None:
        window_end = today
        window_start = today - timedelta(days=GIT_DATE_LOOKBACK_DAYS - 1)
    else:
        window_start = start or end or today
        window_end = end or start or today
        if window_start > window_end:
            window_start, window_end = window_end, window_start
    return _iter_days(window_start, window_end)


def _merge_date_counts(
    task_dates: list[dict],
    git_counts: dict[str, int],
    file_counts: dict[str, int] | None = None,
) -> list[dict]:
    merged: dict[str, dict] = {}
    for item in task_dates:
        day = str(item["date"])
        merged[day] = {
            "date": day,
            "count": int(item["count"]),
            "git_count": 0,
            "file_count": 0,
        }
    for key, counts in (("git_count", git_counts), ("file_count", file_counts or {})):
        for day, value in counts.items():
            row = merged.setdefault(
                day, {"date": day, "count": 0, "git_count": 0, "file_count": 0}
            )
            row[key] = int(value)
    return sorted(merged.values(), key=lambda item: item["date"], reverse=True)


def _with_readable_flags(tasks: list[dict]) -> list[dict]:
    for task in tasks:
        for item in task.get("files") or []:
            item["readable"] = is_readable(str(item["name"]))
    return tasks


@router.get("/api/weekly-report/dates", response_model=WeeklyReportDatesOut)
def weekly_report_dates(
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    only_my_commits: bool = Query(default=True),
) -> dict:
    git_counts, file_counts = collect_date_counts(
        _git_window(start, end),
        only_my_commits=only_my_commits,
    )
    return {
        "dates": _merge_date_counts(db.list_completed_dates(), git_counts, file_counts),
        "weekly_report_prompt": db.load_weekly_report_prompt(),
    }


@router.post("/api/weekly-report/tasks", response_model=WeeklyReportTasksOut)
def weekly_report_tasks(payload: WeeklyReportTasksRequest) -> dict:
    dates = _date_texts(payload.dates)
    tasks = _with_readable_flags(db.list_completed_tasks_on_dates(dates))
    incomplete: list[dict] = []
    if payload.include_incomplete:
        incomplete = db.list_incomplete_tasks()
    return {
        "tasks": tasks,
        "incomplete_tasks": incomplete,
        "git_projects": folders_for_dates(
            dates,
            only_my_commits=payload.only_my_commits,
        ),
    }


@router.get("/api/weekly-report/unassigned-folder", response_model=UnassignedFolderOut)
def get_unassigned_folder() -> dict:
    return {"path": db.load_unassigned_folder()}


@router.put("/api/weekly-report/unassigned-folder", response_model=UnassignedFolderOut)
def save_unassigned_folder(payload: UnassignedFolderUpdate) -> dict:
    return {"path": db.save_unassigned_folder(bind_folder_path(payload.path))}


@router.put("/api/weekly-report/prompt", response_model=WeeklyReportPromptOut)
def save_weekly_report_prompt(payload: WeeklyReportPromptUpdate) -> dict:
    saved = db.save_weekly_report_prompt(payload.weekly_report_prompt)
    return {"weekly_report_prompt": saved}


@router.post("/api/weekly-report/generate", response_model=WeeklyReportGenerateOut)
def generate_report(payload: WeeklyReportGenerateRequest) -> dict:
    loaded = db.get_tasks_by_ids(payload.task_ids)
    tasks = [item for item in loaded if item.get("status") == "done"]
    dates = _date_texts(payload.dates)
    is_ai = payload.mode == MODE_AI
    budget = ContentBudget() if is_ai else None
    git_commits = load_selected_commits(
        payload.git_commits,
        dates,
        only_my_commits=payload.only_my_commits,
    )
    folder_files = load_selected_files(payload.folder_files, dates, budget)
    if budget is not None:
        attach_task_file_contents(tasks, payload.task_file_read_ids, budget)
    if not tasks and not git_commits and not folder_files:
        raise HTTPException(status_code=400, detail="没有可生成的已完成任务、提交或文件")
    incomplete = db.list_incomplete_tasks() if payload.include_incomplete else None
    git_material = git_commits if payload.git_commits else None
    file_material = folder_files if payload.folder_files else None
    if not is_ai:
        return {"text": format_plain_report(tasks, incomplete, git_material, file_material)}
    status = public_settings()
    if not status["ai_ready"]:
        raise HTTPException(
            status_code=400,
            detail=str(status["ai_note"] or "还没有配置 LLM，请先到设置页填写接口信息"),
        )
    prompt = _maybe_save_prompt(payload.prompt)
    try:
        text = generate_weekly_report(tasks, prompt, incomplete, git_material, file_material)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"text": text}
