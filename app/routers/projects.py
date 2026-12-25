"""项目接口。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core import db
from app.core.schemas import ProjectCreate, ProjectOut, ProjectUpdate
from app.services.folder_reader import validate_folder

router = APIRouter(prefix="/api/projects", tags=["projects"])


def bind_folder_path(path: str) -> str:
    """校验要关联的文件夹；是 Git 仓库时返回仓库根目录。"""
    text = str(path or "").strip()
    if not text:
        return ""
    checked = validate_folder(text)
    if not checked["ok"]:
        raise HTTPException(status_code=400, detail=str(checked["message"] or "文件夹路径无效"))
    return str(checked["path"])


@router.get("", response_model=list[ProjectOut])
def list_projects(include_archived: bool = Query(default=False)) -> list[dict]:
    return db.list_projects(include_archived=include_archived)


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate) -> dict:
    git_repo_path = bind_folder_path(payload.git_repo_path)
    return db.create_project(payload.name, payload.summary, git_repo_path)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: int) -> dict:
    project = db.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(project_id: int, payload: ProjectUpdate) -> dict:
    fields = payload.model_dump(exclude_unset=True)
    if "git_repo_path" in fields:
        fields["git_repo_path"] = bind_folder_path(str(fields.get("git_repo_path") or ""))
    project = db.update_project(project_id, fields)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: int) -> None:
    if not db.delete_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
