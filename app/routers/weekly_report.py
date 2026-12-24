"""周报日期查询、提示词保存与纯文本生成。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import db
from app.schemas import (
    WeeklyReportDatesOut,
    WeeklyReportGenerateOut,
    WeeklyReportGenerateRequest,
    WeeklyReportPromptOut,
    WeeklyReportPromptUpdate,
    WeeklyReportTasksOut,
    WeeklyReportTasksRequest,
)
from app.services.llm import LLMError, format_plain_report, generate_weekly_report
from app.settings import llm_ready

router = APIRouter(tags=["weekly-report"])


def _date_texts(dates: list) -> list[str]:
    return [item.isoformat() for item in dates]


def _maybe_save_prompt(prompt: str) -> str:
    saved = db.load_weekly_report_prompt()
    if prompt != saved:
        return db.save_weekly_report_prompt(prompt)
    return saved


@router.get("/api/weekly-report/dates", response_model=WeeklyReportDatesOut)
def weekly_report_dates() -> dict:
    return {
        "dates": db.list_completed_dates(),
        "weekly_report_prompt": db.load_weekly_report_prompt(),
    }


@router.post("/api/weekly-report/tasks", response_model=WeeklyReportTasksOut)
def weekly_report_tasks(payload: WeeklyReportTasksRequest) -> dict:
    tasks = db.list_completed_tasks_on_dates(_date_texts(payload.dates))
    incomplete: list[dict] = []
    if payload.include_incomplete:
        incomplete = db.list_incomplete_tasks()
    return {"tasks": tasks, "incomplete_tasks": incomplete}


@router.put("/api/weekly-report/prompt", response_model=WeeklyReportPromptOut)
def save_weekly_report_prompt(payload: WeeklyReportPromptUpdate) -> dict:
    saved = db.save_weekly_report_prompt(payload.weekly_report_prompt)
    return {"weekly_report_prompt": saved}


@router.post("/api/weekly-report/generate", response_model=WeeklyReportGenerateOut)
def generate_report(payload: WeeklyReportGenerateRequest) -> dict:
    prompt = _maybe_save_prompt(payload.prompt)
    loaded = db.get_tasks_by_ids(payload.task_ids)
    tasks = [item for item in loaded if item.get("status") == "done"]
    if not tasks:
        raise HTTPException(status_code=400, detail="没有可生成的已完成任务")
    incomplete = db.list_incomplete_tasks() if payload.include_incomplete else None
    if payload.mode == "plain":
        return {"text": format_plain_report(tasks, incomplete)}
    if not llm_ready():
        raise HTTPException(
            status_code=400,
            detail="还没有配置 LLM，请先到设置页填写接口信息",
        )
    try:
        text = generate_weekly_report(tasks, prompt, incomplete)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"text": text}
