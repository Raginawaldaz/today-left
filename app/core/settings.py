"""读写当前登录账户的 LLM 配置与 Git 作者信息。API Key 只存在加密保险库中，不回传给前端。"""

from __future__ import annotations

from typing import Any

from app.core.db import connect, load_git_author_settings, save_git_author_settings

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


def public_settings() -> dict[str, Any]:
    data = load_settings()
    authors = load_git_authors()
    configured = bool(data["llm_base_url"] and data["llm_api_key"] and data["llm_model"])
    return {
        "llm_base_url": data["llm_base_url"],
        "llm_model": data["llm_model"],
        "llm_supports_vision": data["llm_supports_vision"],
        "llm_key_set": bool(data["llm_api_key"]),
        "llm_configured": configured,
        "git_author_names": authors["git_author_names"],
        "git_author_emails": authors["git_author_emails"],
    }


def llm_ready() -> bool:
    return public_settings()["llm_configured"]
