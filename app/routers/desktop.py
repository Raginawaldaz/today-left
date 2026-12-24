"""桌面偏好接口：是否打开桌宠。"""

from __future__ import annotations

from fastapi import APIRouter

from app.pet_window import pet_enabled, set_pet_enabled
from app.schemas import DesktopPrefsOut, DesktopPrefsUpdate

router = APIRouter(tags=["desktop"])


@router.get("/api/desktop/prefs", response_model=DesktopPrefsOut)
def get_desktop_prefs() -> dict:
    return {"pet_enabled": pet_enabled()}


@router.put("/api/desktop/prefs", response_model=DesktopPrefsOut)
def put_desktop_prefs(payload: DesktopPrefsUpdate) -> dict:
    return {"pet_enabled": set_pet_enabled(payload.pet_enabled)}
