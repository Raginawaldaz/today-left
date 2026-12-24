"""调用 OpenAI 兼容接口，把文字整理成项目草稿。"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import httpx2
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from app.db import append_llm_log
from app.logging_setup import log_llm_failure
from app.schemas import ExtractDraft
from app.session import SessionError
from app.settings import load_settings

SYSTEM_PROMPT = """你是工作清单助手。根据用户输入，整理出项目和待办。
只返回 JSON，不要 Markdown，不要解释。格式如下：
{"projects":[{"name":"","summary":"","tasks":[{"title":"","detail":"","priority":"medium","due_date":null}]}]}
规则：
- priority 只能是 high、medium、low
- due_date 用 YYYY-MM-DD；原文没有提到日期就填 null，不要猜测
- 相对日期按给定的今天来换算
- 能归入已有项目时，name 必须与已有项目名完全一致
- 没有明确项目时，用一个简短项目名概括这批事项
"""


class LLMError(Exception):
    pass


def _client() -> tuple[OpenAI, dict[str, Any]]:
    settings = load_settings()
    if not (settings["llm_base_url"] and settings["llm_api_key"] and settings["llm_model"]):
        raise LLMError("还没有配置 LLM，请先到设置页填写接口信息")
    local = any(host in settings["llm_base_url"] for host in ("localhost", "127.0.0.1"))
    http_client = httpx2.Client(timeout=60.0, trust_env=not local)
    client = OpenAI(
        base_url=settings["llm_base_url"],
        api_key=settings["llm_api_key"],
        http_client=http_client,
    )
    return client, settings


def _extract_json(text: str) -> dict[str, Any]:
    raw = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.S)
    if fenced:
        raw = fenced.group(1)
    else:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            raw = raw[start : end + 1]
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("返回内容不是对象")
    return data


def _build_user_prompt(text: str, today: date, project_names: list[str]) -> str:
    names = "、".join(project_names) if project_names else "（暂无）"
    return (
        f"今天是 {today.isoformat()}。\n"
        f"已有项目：{names}\n"
        f"用户输入：\n{text.strip()}"
    )


def _safe_record_llm_log(
    settings: dict[str, Any],
    status: str,
    error_summary: str = "",
) -> None:
    try:
        append_llm_log(
            str(settings.get("llm_base_url") or ""),
            str(settings.get("llm_model") or ""),
            status,
            error_summary,
        )
    except SessionError:
        return


def complete_json(messages: list[dict[str, Any]]) -> str:
    client, settings = _client()
    try:
        response = client.chat.completions.create(
            model=settings["llm_model"],
            messages=messages,
            temperature=0.2,
        )
        content = response.choices[0].message.content or ""
    except APITimeoutError as exc:
        log_llm_failure("llm_request_timeout")
        _safe_record_llm_log(settings, "timeout", "timeout")
        raise LLMError("识别失败：请求超时") from exc
    except APIStatusError as exc:
        status_code = int(exc.status_code)
        log_llm_failure("llm_request_failed", status_code)
        _safe_record_llm_log(settings, str(status_code), f"status={status_code}")
        raise LLMError("识别失败：模型服务返回错误") from exc
    except APIConnectionError as exc:
        log_llm_failure("llm_request_failed")
        _safe_record_llm_log(settings, "connection_error", "connection_error")
        raise LLMError("识别失败：无法连接模型服务") from exc
    except LLMError:
        raise
    except Exception as exc:
        log_llm_failure("llm_request_failed")
        _safe_record_llm_log(settings, "error", type(exc).__name__)
        raise LLMError("识别失败：模型请求失败") from exc
    _safe_record_llm_log(settings, "ok", "")
    return content


def extract_from_text(
    text: str,
    today: date,
    project_names: list[str],
    images: list[tuple[str, str]] | None = None,
) -> ExtractDraft:
    images = images or []
    if not text.strip() and not images:
        raise LLMError("请先输入文字或截图")
    settings = load_settings()
    if images and not settings["llm_supports_vision"]:
        raise LLMError("当前模型不支持图片，请改用文字，或在设置里勾选支持图片的模型")

    user_content: Any
    prompt = _build_user_prompt(text or "（用户只提供了截图，请根据图片整理）", today, project_names)
    if images:
        user_content = [{"type": "text", "text": prompt}]
        for mime, data in images:
            user_content.append(
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}
            )
    else:
        user_content = prompt

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    last_error = "模型返回格式无法解析"
    for _ in range(2):
        try:
            content = complete_json(messages)
            data = _extract_json(content)
            draft = ExtractDraft.model_validate(data)
            if not draft.projects:
                raise ValueError("没有识别出项目")
            return draft
        except LLMError:
            raise
        except Exception:
            last_error = "模型返回格式无法解析"
            messages.append({"role": "user", "content": "上次输出无法解析，请只返回符合格式的 JSON。"})
    raise LLMError(f"识别失败：{last_error}")
