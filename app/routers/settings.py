"""LLM 设置接口。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.core.schemas import SettingsOut, SettingsUpdate
from app.core.settings import load_git_authors, load_settings, public_settings, save_git_authors, save_settings

router = APIRouter(tags=["settings"])


@router.get("/api/settings", response_model=SettingsOut)
def get_settings() -> dict:
    return public_settings()


@router.put("/api/settings", response_model=SettingsOut)
def put_settings(payload: SettingsUpdate) -> dict:
    current = load_settings()
    new_url = payload.llm_base_url
    url_changed = new_url != current["llm_base_url"]
    incoming_key = payload.llm_api_key

    if url_changed and new_url and not incoming_key:
        raise HTTPException(status_code=400, detail="修改接口地址后需要重新填写 API Key")

    if incoming_key:
        api_key = incoming_key
    elif not new_url:
        api_key = ""
    else:
        api_key = current["llm_api_key"]

    save_settings(
        {
            "llm_base_url": new_url,
            "llm_api_key": api_key,
            "llm_model": payload.llm_model,
            "llm_supports_vision": payload.llm_supports_vision,
        }
    )
    if payload.git_author_names is not None or payload.git_author_emails is not None:
        current_authors = load_git_authors()
        save_git_authors(
            payload.git_author_names
            if payload.git_author_names is not None
            else current_authors["git_author_names"],
            payload.git_author_emails
            if payload.git_author_emails is not None
            else current_authors["git_author_emails"],
        )
    return public_settings()


@router.get("/api/llm/status", response_model=SettingsOut)
def llm_status() -> dict:
    return public_settings()
