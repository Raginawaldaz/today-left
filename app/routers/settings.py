"""LLM 设置与本机 Agent 生成方式接口。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.agent.textgen import (
    TEXT_AGENTS,
    cancel_text_jobs,
    default_text_agent_id,
    list_text_agents,
    text_agent_choices,
)
from app.core.schemas import (
    AiAgentOptionsOut,
    AiAgentsOut,
    AiCancelOut,
    SettingsOut,
    SettingsUpdate,
)
from app.core.settings import (
    AI_SOURCE_AGENT,
    load_ai_source,
    load_git_authors,
    load_settings,
    public_settings,
    save_ai_source,
    save_git_authors,
    save_settings,
)

router = APIRouter(tags=["settings"])

AGENT_NOT_SUPPORTED = "这个 Agent 暂不能用来整理文字，请重新选择"
AGENT_REQUIRED = "请先选择一个本机 Agent"


@router.get("/api/settings", response_model=SettingsOut)
def get_settings() -> dict:
    return public_settings()


def _save_ai_source(payload: SettingsUpdate) -> None:
    """只在请求带了相关字段时更新生成方式，其余保持不变。"""
    fields = (
        payload.ai_source,
        payload.ai_agent_id,
        payload.ai_agent_model,
        payload.ai_agent_effort,
    )
    if all(item is None for item in fields):
        return
    current = load_ai_source()
    source = payload.ai_source if payload.ai_source is not None else current["ai_source"]
    agent_id = payload.ai_agent_id if payload.ai_agent_id is not None else current["ai_agent_id"]
    model = payload.ai_agent_model if payload.ai_agent_model is not None else current["ai_agent_model"]
    effort = (
        payload.ai_agent_effort if payload.ai_agent_effort is not None else current["ai_agent_effort"]
    )
    if source == AI_SOURCE_AGENT:
        if not agent_id:
            raise HTTPException(status_code=400, detail=AGENT_REQUIRED)
        if agent_id not in TEXT_AGENTS:
            raise HTTPException(status_code=400, detail=AGENT_NOT_SUPPORTED)
    if agent_id != current["ai_agent_id"] and payload.ai_agent_model is None:
        model = ""
    if agent_id != current["ai_agent_id"] and payload.ai_agent_effort is None:
        effort = ""
    save_ai_source(source, agent_id, model, effort)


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

    _save_ai_source(payload)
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


@router.get("/api/ai/agents", response_model=AiAgentsOut)
def ai_agents() -> dict:
    """列出本机 Agent 及能否用来整理文字。"""
    agents = list_text_agents()
    return {"agents": agents, "default_agent_id": default_text_agent_id(agents)}


@router.get("/api/ai/agent-options", response_model=AiAgentOptionsOut)
def ai_agent_options(harness_id: str = Query(default="", max_length=40)) -> dict:
    """返回该 Agent 可选的模型与思考强度。"""
    return text_agent_choices(harness_id)


@router.post("/api/ai/cancel", response_model=AiCancelOut)
def ai_cancel() -> dict:
    """取消正在由本机 Agent 执行的整理任务。"""
    return {"cancelled": cancel_text_jobs()}
