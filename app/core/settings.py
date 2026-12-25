"""读写当前登录账户的 LLM 配置与 Git 作者信息。API Key 只存在加密保险库中，不回传给前端。"""

from __future__ import annotations

from typing import Any

from app.agent.textgen import (
    clean_choice,
    text_agent_name,
    text_agent_state,
    text_agent_supports_images,
)
from app.core.db import (
    connect,
    load_ai_source_settings,
    load_git_author_settings,
    save_ai_source_settings,
    save_git_author_settings,
)

AI_SOURCE_API = "api"
AI_SOURCE_AGENT = "agent"
AI_SOURCES = (AI_SOURCE_API, AI_SOURCE_AGENT)

DEFAULTS = {
    "llm_base_url": "",
    "llm_api_key": "",
    "llm_model": "",
    "llm_supports_vision": False,
}

GIT_AUTHOR_MAX = 2000


def _normalize(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "llm_base_url": str(data.get("llm_base_url") or "").strip(),
        "llm_api_key": str(data.get("llm_api_key") or "").strip(),
        "llm_model": str(data.get("llm_model") or "").strip(),
        "llm_supports_vision": bool(data.get("llm_supports_vision")),
    }


def load_settings() -> dict[str, Any]:
    data = dict(DEFAULTS)
    with connect() as conn:
        row = conn.execute("SELECT * FROM account_settings WHERE id = 1").fetchone()
    if row is not None:
        data.update(
            {
                "llm_base_url": row["llm_base_url"],
                "llm_api_key": row["llm_api_key"],
                "llm_model": row["llm_model"],
                "llm_supports_vision": bool(row["llm_supports_vision"]),
            }
        )
    return _normalize(data)


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    payload = _normalize(data)
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO account_settings (
                id, llm_base_url, llm_api_key, llm_model, llm_supports_vision
            ) VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                llm_base_url = excluded.llm_base_url,
                llm_api_key = excluded.llm_api_key,
                llm_model = excluded.llm_model,
                llm_supports_vision = excluded.llm_supports_vision
            """,
            (
                payload["llm_base_url"],
                payload["llm_api_key"],
                payload["llm_model"],
                int(payload["llm_supports_vision"]),
            ),
        )
    return payload


def _clip_author_text(value: str) -> str:
    return str(value or "")[:GIT_AUTHOR_MAX]


def load_git_authors() -> dict[str, str]:
    data = load_git_author_settings()
    return {
        "git_author_names": _clip_author_text(data["git_author_names"]),
        "git_author_emails": _clip_author_text(data["git_author_emails"]),
    }


def save_git_authors(names: str, emails: str) -> dict[str, str]:
    return save_git_author_settings(
        _clip_author_text(names).strip(),
        _clip_author_text(emails).strip(),
    )


def load_ai_source() -> dict[str, str]:
    """读取生成方式（API 密钥或本机 Agent）及所选 Agent。"""
    data = load_ai_source_settings()
    source = data["ai_source"] if data["ai_source"] in AI_SOURCES else AI_SOURCE_API
    return {
        "ai_source": source,
        "ai_agent_id": data["ai_agent_id"].strip(),
        "ai_agent_model": clean_choice(data["ai_agent_model"]),
        "ai_agent_effort": clean_choice(data["ai_agent_effort"]),
    }


def save_ai_source(source: str, agent_id: str, model: str, effort: str) -> dict[str, str]:
    """保存生成方式与所选 Agent；模型和强度只保留安全取值。"""
    clean_source = source if source in AI_SOURCES else AI_SOURCE_API
    save_ai_source_settings(
        clean_source,
        str(agent_id or "").strip(),
        clean_choice(model),
        clean_choice(effort),
    )
    return load_ai_source()


def _ai_status(source: dict[str, str], llm_configured: bool, vision: bool) -> dict[str, Any]:
    if source["ai_source"] != AI_SOURCE_AGENT:
        return {
            "ai_ready": llm_configured,
            "ai_supports_vision": vision,
            "ai_label": "API 密钥",
            "ai_note": "" if llm_configured else "还没有配置 LLM，请先到设置页填写接口信息",
        }
    agent_id = source["ai_agent_id"]
    usable, note = text_agent_state(agent_id)
    return {
        "ai_ready": usable,
        "ai_supports_vision": usable and text_agent_supports_images(agent_id),
        "ai_label": text_agent_name(agent_id) if agent_id else "本机 Agent",
        "ai_note": note,
    }


def public_settings() -> dict[str, Any]:
    data = load_settings()
    authors = load_git_authors()
    source = load_ai_source()
    configured = bool(data["llm_base_url"] and data["llm_api_key"] and data["llm_model"])
    return {
        "llm_base_url": data["llm_base_url"],
        "llm_model": data["llm_model"],
        "llm_supports_vision": data["llm_supports_vision"],
        "llm_key_set": bool(data["llm_api_key"]),
        "llm_configured": configured,
        "git_author_names": authors["git_author_names"],
        "git_author_emails": authors["git_author_emails"],
        **source,
        **_ai_status(source, configured, data["llm_supports_vision"]),
    }


def llm_ready() -> bool:
    return public_settings()["llm_configured"]
