"""桌宠本机接口：用专用令牌读取和更新今日清单。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.pet.service import PetAccessError, pet_snapshot, quick_add, set_done

router = APIRouter(prefix="/api/pet", tags=["pet"])


class PetDoneRequest(BaseModel):
    id: int
    done: bool = True


class PetAddRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    due_date: str | None = None


def _raise_access(exc: PetAccessError) -> None:
    status = 401 if exc.detail == "请先登录" else 400
    if exc.detail == "任务不存在":
        status = 404
    raise HTTPException(status_code=status, detail=exc.detail) from exc


@router.get("/board")
def pet_board() -> dict:
    try:
        return pet_snapshot()
    except PetAccessError as exc:
        _raise_access(exc)
        raise


@router.post("/done")
def pet_done(payload: PetDoneRequest) -> dict:
    try:
        return set_done(payload.id, payload.done)
    except PetAccessError as exc:
        _raise_access(exc)
        raise


@router.post("/add")
def pet_add(payload: PetAddRequest) -> dict:
    try:
        return quick_add(payload.title, payload.due_date)
    except PetAccessError as exc:
        _raise_access(exc)
        raise
