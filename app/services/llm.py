"""调用 OpenAI 兼容接口，把文字整理成项目草稿。"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import httpx2
from openai import OpenAI

from app.schemas import ExtractDraft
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


def complete_json(messages: list[dict[str, Any]]) -> str:
    client, settings = _client()
    response = client.chat.completions.create(
        model=settings["llm_model"],
        messages=messages,
        temperature=0.2,
    )
    content = response.choices[0].message.content or ""
    return content


def extract_from_text(text: str, today: date, project_names: list[str]) -> ExtractDraft:
    if not text.strip():
        raise LLMError("请先输入要整理的内容")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_prompt(text, today, project_names)},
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
        except Exception as exc:
            last_error = str(exc) or last_error
            messages.append({"role": "user", "content": "上次输出无法解析，请只返回符合格式的 JSON。"})
    raise LLMError(f"识别失败：{last_error}")
