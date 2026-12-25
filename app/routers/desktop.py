"""桌面偏好接口：是否打开桌宠、桌宠大小，以及自定义桌宠形象。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from starlette.datastructures import UploadFile

from app.pet.profile import (
    IMAGE_MAX_BYTES,
    profile_payload,
    reset_profile,
    save_image,
    save_name,
)
from app.pet.window import pet_enabled, pet_size, set_pet_enabled, set_pet_size
from app.core.schemas import (
    DesktopPrefsOut,
    DesktopPrefsUpdate,
    PetImageState,
    PetProfileNameUpdate,
    PetProfileOut,
)

router = APIRouter(tags=["desktop"])
UPLOAD_READ_LIMIT = IMAGE_MAX_BYTES + 1


def _prefs_payload() -> dict:
    return {"pet_enabled": pet_enabled(), "pet_size": pet_size()}


@router.get("/api/desktop/prefs", response_model=DesktopPrefsOut)
def get_desktop_prefs() -> dict:
    return _prefs_payload()


@router.put("/api/desktop/prefs", response_model=DesktopPrefsOut)
def put_desktop_prefs(payload: DesktopPrefsUpdate) -> dict:
    if payload.pet_enabled is not None:
        set_pet_enabled(payload.pet_enabled)
    if payload.pet_size is not None:
        set_pet_size(payload.pet_size)
    return _prefs_payload()


@router.get("/api/desktop/pet-profile", response_model=PetProfileOut)
def get_pet_profile() -> dict:
    return profile_payload()


@router.put("/api/desktop/pet-profile", response_model=PetProfileOut)
def put_pet_profile(payload: PetProfileNameUpdate) -> dict:
    try:
        save_name(payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return profile_payload()


@router.put("/api/desktop/pet-profile/images/{state}", response_model=PetProfileOut)
async def put_pet_profile_image(state: PetImageState, request: Request) -> dict:
    data = await _read_uploaded_image(request)
    try:
        save_image(state, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return profile_payload()


@router.delete("/api/desktop/pet-profile", response_model=PetProfileOut)
def delete_pet_profile() -> dict:
    reset_profile()
    return profile_payload()


async def _read_uploaded_image(request: Request) -> bytes:
    content_type = (request.headers.get("content-type") or "").lower()
    if not content_type.startswith("multipart/form-data"):
        raise HTTPException(status_code=400, detail="请上传图片文件")
    form = await request.form()
    upload = form.get("image")
    if not isinstance(upload, UploadFile):
        raise HTTPException(status_code=400, detail="请上传图片文件")
    data = await upload.read(UPLOAD_READ_LIMIT)
    if len(data) > IMAGE_MAX_BYTES:
        raise HTTPException(status_code=400, detail="图片不能超过 1MB")
    return data
