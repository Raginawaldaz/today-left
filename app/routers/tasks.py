"""任务与今日清单接口。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core import db
from app.core.schemas import TaskCreate, TaskOut, TaskStatus, TaskUpdate, TodayOut

router = APIRouter(tags=["tasks"])


@router.get("/api/today", response_model=TodayOut)
def today_board() -> dict:
    return db.today_board()


@router.get("/api/tasks", response_model=list[TaskOut])
def list_tasks(
    project_id: int | None = Query(default=None),
    status: TaskStatus | None = Query(default=None),
) -> list[dict]:
    return db.list_tasks(project_id=project_id, status=status)


@router.post("/api/tasks", response_model=TaskOut, status_code=201)
def create_task(payload: TaskCreate) -> dict:
    try:
        return db.create_task(
            payload.title,
            payload.detail,
            payload.project_id,
            payload.priority,
            payload.due_date,
            payload.due_time,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/tasks/restore", response_model=TaskOut)
def restore_task(payload: TaskOut) -> dict:
    if db.get_task(payload.id) is not None:
        raise HTTPException(status_code=409, detail="任务已存在")
    try:
        return db.restore_task(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/tasks/{task_id}", response_model=TaskOut)
def get_task(task_id: int) -> dict:
    task = db.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.patch("/api/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: int, payload: TaskUpdate) -> dict:
    fields = payload.model_dump(exclude_unset=True)
    try:
        task = db.update_task(task_id, fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.delete("/api/tasks/{task_id}", response_model=TaskOut)
def delete_task(task_id: int) -> dict:
    task = db.delete_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task
