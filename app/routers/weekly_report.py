"""周报日期查询、提示词保存与纯文本生成。"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query

from app.core import db
from app.core.schemas import (
    WeeklyReportDatesOut,
    WeeklyReportGenerateOut,
    WeeklyReportGenerateRequest,
    WeeklyReportPromptOut,
    WeeklyReportPromptUpdate,
    WeeklyReportTasksOut,
    WeeklyReportTasksRequest,
)
from app.services.git_reader import list_commit_dates, list_commits, load_commits_by_hashes
from app.services.llm import LLMError, format_plain_report, generate_weekly_report
from app.core.settings import load_git_authors, public_settings

router = APIRouter(tags=["weekly-report"])
GIT_DATE_LOOKBACK_DAYS = 366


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
) -> list[dict]:
    merged: dict[str, dict] = {}
    for item in task_dates:
        day = str(item["date"])
        merged[day] = {
            "date": day,
            "count": int(item["count"]),
            "git_count": 0,
        }
    for day, git_count in git_counts.items():
        if day not in merged:
            merged[day] = {"date": day, "count": 0, "git_count": int(git_count)}
        else:
            merged[day]["git_count"] = int(git_count)
    return sorted(merged.values(), key=lambda item: item["date"], reverse=True)


def _collect_git_date_counts(
    days: list[str],
    *,
    only_my_commits: bool,
) -> dict[str, int]:
    authors = load_git_authors()
    totals: dict[str, int] = {}
    for project in db.list_git_bound_projects():
        listed = list_commit_dates(
            str(project.get("git_repo_path") or ""),
            days,
            only_my_commits=only_my_commits,
            author_names=authors["git_author_names"],
            author_emails=authors["git_author_emails"],
        )
        if not listed["ok"]:
            continue
        for day, count in listed["counts"].items():
            totals[day] = totals.get(day, 0) + int(count)
    return totals


def _git_projects_for_dates(
    dates: list[str],
    *,
    only_my_commits: bool,
) -> list[dict]:
    authors = load_git_authors()
    projects: list[dict] = []
    for project in db.list_git_bound_projects():
        listed = list_commits(
            str(project.get("git_repo_path") or ""),
            dates,
            only_my_commits=only_my_commits,
            author_names=authors["git_author_names"],
            author_emails=authors["git_author_emails"],
        )
        projects.append(
            {
                "project_id": int(project["id"]),
                "project_name": str(project["name"]),
                "git_repo_path": str(project.get("git_repo_path") or ""),
                "warning": listed.get("warning") or "",
                "commits": listed.get("commits") or [],
            }
        )
    return projects


def _load_selected_git_commits(
    selections: list,
    dates: list[str],
    *,
    only_my_commits: bool,
) -> list[dict]:
    authors = load_git_authors()
    loaded: list[dict] = []
    for item in selections:
        project = db.get_project(int(item.project_id))
        if project is None:
            continue
        repo_path = str(project.get("git_repo_path") or "")
        if not repo_path:
            continue
        result = load_commits_by_hashes(
            repo_path,
            list(item.hashes or []),
            dates=dates or None,
            only_my_commits=only_my_commits,
            author_names=authors["git_author_names"],
            author_emails=authors["git_author_emails"],
        )
        for commit in result.get("commits") or []:
            payload = dict(commit)
            payload["project_id"] = int(project["id"])
            payload["project_name"] = str(project["name"])
            loaded.append(payload)
    return loaded


@router.get("/api/weekly-report/dates", response_model=WeeklyReportDatesOut)
def weekly_report_dates(
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    only_my_commits: bool = Query(default=True),
) -> dict:
    git_counts = _collect_git_date_counts(
        _git_window(start, end),
        only_my_commits=only_my_commits,
    )
    return {
        "dates": _merge_date_counts(db.list_completed_dates(), git_counts),
        "weekly_report_prompt": db.load_weekly_report_prompt(),
    }


@router.post("/api/weekly-report/tasks", response_model=WeeklyReportTasksOut)
def weekly_report_tasks(payload: WeeklyReportTasksRequest) -> dict:
    dates = _date_texts(payload.dates)
    tasks = db.list_completed_tasks_on_dates(dates)
    incomplete: list[dict] = []
    if payload.include_incomplete:
        incomplete = db.list_incomplete_tasks()
    return {
        "tasks": tasks,
        "incomplete_tasks": incomplete,
        "git_projects": _git_projects_for_dates(
            dates,
            only_my_commits=payload.only_my_commits,
        ),
    }


@router.put("/api/weekly-report/prompt", response_model=WeeklyReportPromptOut)
def save_weekly_report_prompt(payload: WeeklyReportPromptUpdate) -> dict:
    saved = db.save_weekly_report_prompt(payload.weekly_report_prompt)
    return {"weekly_report_prompt": saved}


@router.post("/api/weekly-report/generate", response_model=WeeklyReportGenerateOut)
def generate_report(payload: WeeklyReportGenerateRequest) -> dict:
    loaded = db.get_tasks_by_ids(payload.task_ids)
    tasks = [item for item in loaded if item.get("status") == "done"]
    git_commits = _load_selected_git_commits(
        payload.git_commits,
        _date_texts(payload.dates),
        only_my_commits=payload.only_my_commits,
    )
    if not tasks and not git_commits:
        raise HTTPException(status_code=400, detail="没有可生成的已完成任务或 Git 提交")
    incomplete = db.list_incomplete_tasks() if payload.include_incomplete else None
    git_material = git_commits if payload.git_commits else None
    if payload.mode == "plain":
        return {"text": format_plain_report(tasks, incomplete, git_material)}
    status = public_settings()
    if not status["ai_ready"]:
        raise HTTPException(
            status_code=400,
            detail=str(status["ai_note"] or "还没有配置 LLM，请先到设置页填写接口信息"),
        )
    prompt = _maybe_save_prompt(payload.prompt)
    try:
        text = generate_weekly_report(tasks, prompt, incomplete, git_material)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"text": text}
