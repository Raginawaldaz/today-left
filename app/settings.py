"""读写本机 LLM 配置。API Key 只存在数据目录，不回传给前端。"""

from __future__ import annotations

import json
from typing import Any

from app.paths import config_path

DEFAULTS = {
    "llm_base_url": "",
    "llm_api_key": "",
    "llm_model": "",
    "llm_supports_vision": False,
}


def load_settings() -> dict[str, Any]:
    path = config_path()
    data = dict(DEFAULTS)
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        if isinstance(raw, dict):
            data.update({key: raw.get(key, DEFAULTS[key]) for key in DEFAULTS})
    data["llm_base_url"] = str(data.get("llm_base_url") or "").strip()
    data["llm_api_key"] = str(data.get("llm_api_key") or "").strip()
    data["llm_model"] = str(data.get("llm_model") or "").strip()
    data["llm_supports_vision"] = bool(data.get("llm_supports_vision"))
    return data


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    path = config_path()
    payload = {
        "llm_base_url": str(data.get("llm_base_url") or "").strip(),
        "llm_api_key": str(data.get("llm_api_key") or "").strip(),
        "llm_model": str(data.get("llm_model") or "").strip(),
        "llm_supports_vision": bool(data.get("llm_supports_vision")),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def public_settings() -> dict[str, Any]:
    data = load_settings()
    configured = bool(data["llm_base_url"] and data["llm_api_key"] and data["llm_model"])
    return {
        "llm_base_url": data["llm_base_url"],
        "llm_model": data["llm_model"],
        "llm_supports_vision": data["llm_supports_vision"],
        "llm_key_set": bool(data["llm_api_key"]),
        "llm_configured": configured,
    }


def llm_ready() -> bool:
    return public_settings()["llm_configured"]
