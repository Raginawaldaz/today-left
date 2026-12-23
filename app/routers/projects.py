"""项目接口。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app import db
from app.schemas import ProjectCreate, ProjectOut, ProjectUpdate

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("", response_model=list[ProjectOut])
def list_projects(include_archived: bool = Query(default=False)) -> list[dict]:
    return db.list_projects(include_archived=include_archived)


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate) -> dict:
    return db.create_project(payload.name, payload.summary)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: int) -> dict:
    project = db.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(project_id: int, payload: ProjectUpdate) -> dict:
    fields = payload.model_dump(exclude_unset=True)
    project = db.update_project(project_id, fields)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: int) -> None:
    if not db.delete_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
