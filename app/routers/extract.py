"""智能录入与确认导入。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import db
from app.schemas import ExtractDraft, ExtractRequest, ImportRequest
from app.services.llm import LLMError, extract_from_text
from app.settings import llm_ready

router = APIRouter(tags=["extract"])


@router.post("/api/extract", response_model=ExtractDraft)
def extract(payload: ExtractRequest) -> dict:
    if not llm_ready():
        raise HTTPException(status_code=400, detail="还没有配置 LLM，请先到设置页填写接口信息")
    if not payload.text:
        raise HTTPException(status_code=400, detail="请先输入要整理的内容")
    names = [item["name"] for item in db.list_projects(include_archived=True)]
    try:
        draft = extract_from_text(payload.text, db.local_today(), names)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = draft.model_dump()
    for project in result["projects"]:
        matched = db.find_project_by_name(project["name"])
        if matched:
            project["existing_id"] = matched["id"]
    return result


@router.post("/api/import")
def import_draft(payload: ImportRequest) -> dict:
    if not payload.projects:
        raise HTTPException(status_code=400, detail="没有可保存的内容")
    try:
        return db.import_draft([item.model_dump() for item in payload.projects])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
