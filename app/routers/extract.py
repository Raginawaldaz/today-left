"""智能录入与确认导入。"""

from __future__ import annotations

import base64

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.core import db
from app.core.schemas import ExtractDraft, ExtractRequest, ImportRequest
from app.services.llm import LLMError, extract_from_text, vision_unsupported_detail
from app.core.settings import public_settings

router = APIRouter(tags=["extract"])

ALLOWED_IMAGE_TYPES = {
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/webp": "image/webp",
}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGES = 4


def _draft_response(text: str, images: list[tuple[str, str]]) -> dict:
    status = public_settings()
    if not status["ai_ready"]:
        raise HTTPException(status_code=400, detail=_not_ready_detail(status))
    if not text and not images:
        raise HTTPException(status_code=400, detail="请先输入文字或截图")
    names = [item["name"] for item in db.list_projects(include_archived=True)]
    try:
        draft = extract_from_text(text, db.local_today(), names, images)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = draft.model_dump()
    for project in result["projects"]:
        matched = db.find_project_by_name(project["name"])
        if matched:
            project["existing_id"] = matched["id"]
    return result


def _not_ready_detail(status: dict) -> str:
    return str(status["ai_note"] or "还没有配置 LLM，请先到设置页填写接口信息")


async def _read_images(files: list[UploadFile]) -> list[tuple[str, str]]:
    if len(files) > MAX_IMAGES:
        raise HTTPException(status_code=400, detail="一次最多上传 4 张图片")
    images: list[tuple[str, str]] = []
    for item in files:
        mime = ALLOWED_IMAGE_TYPES.get((item.content_type or "").lower())
        if mime is None:
            raise HTTPException(status_code=400, detail="图片只支持 PNG、JPG、WebP")
        data = await item.read()
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=400, detail="单张图片不能超过 10MB")
        if not data:
            raise HTTPException(status_code=400, detail="图片内容为空")
        images.append((mime, base64.b64encode(data).decode("ascii")))
    return images


@router.post("/api/extract", response_model=ExtractDraft)
async def extract(request: Request) -> dict:
    content_type = (request.headers.get("content-type") or "").lower()
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        text = str(form.get("text") or "").strip()
        files = [item for item in form.getlist("images") if isinstance(item, UploadFile)]
        if files:
            status = public_settings()
            if not status["ai_supports_vision"]:
                raise HTTPException(status_code=400, detail=vision_unsupported_detail(status))
        images = await _read_images(files)
        # 本机 Agent 可能运行数分钟，放到线程池里，避免卡住整个应用
        return await run_in_threadpool(_draft_response, text, images)

    payload = ExtractRequest.model_validate(await request.json())
    return await run_in_threadpool(_draft_response, payload.text, [])


@router.post("/api/import")
def import_draft(payload: ImportRequest) -> dict:
    if not payload.projects:
        raise HTTPException(status_code=400, detail="没有可保存的内容")
    try:
        return db.import_draft([item.model_dump() for item in payload.projects])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
