"""任务与今日清单接口。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from app.core import db
from app.core.schemas import (
    TaskCreate,
    TaskFileCreate,
    TaskFileOut,
    TaskOut,
    TaskStatus,
    TaskUpdate,
    TodayOut,
)

router = APIRouter(tags=["tasks"])


@router.get("/api/today", response_model=TodayOut)
def today_board() -> dict:
    return db.today_board()


@router.get("/api/tasks", response_model=list[TaskOut])
def list_tasks(
    project_id: int | None = Query(default=None),
    status: TaskStatus | None = Query(default=None),
    unassigned: bool = Query(default=False),
) -> list[dict]:
    return db.list_tasks(project_id=project_id, status=status, unassigned=unassigned)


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


def _task_file_payload(item: dict) -> dict:
    return {**item, "exists": Path(item["path"]).is_file()}


def _require_task(task_id: int) -> None:
    if db.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail="任务不存在")


@router.get("/api/tasks/{task_id}/files", response_model=list[TaskFileOut])
def list_task_files(task_id: int) -> list[dict]:
    _require_task(task_id)
    return [_task_file_payload(item) for item in db.list_task_files(task_id)]


@router.post("/api/tasks/{task_id}/files", response_model=TaskFileOut, status_code=201)
def add_task_file(task_id: int, payload: TaskFileCreate) -> dict:
    _require_task(task_id)
    try:
        resolved = Path(payload.path).expanduser().resolve()
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail="文件路径无效") from exc
    if "\x00" in payload.path or not resolved.is_file():
        raise HTTPException(status_code=400, detail="文件不存在或已移动")
    added = db.add_task_file(task_id, str(resolved), db.TASK_FILE_MANUAL)
    if added is None:
        raise HTTPException(status_code=400, detail=f"一个任务最多关联 {db.TASK_FILES_MAX} 个文件")
    return _task_file_payload(added)


@router.delete("/api/tasks/{task_id}/files/{file_id}", status_code=204)
def remove_task_file(task_id: int, file_id: int) -> None:
    if not db.remove_task_file(task_id, file_id):
        raise HTTPException(status_code=404, detail="文件记录不存在")


@router.delete("/api/tasks/{task_id}", response_model=TaskOut)
def delete_task(task_id: int) -> dict:
    task = db.delete_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task
