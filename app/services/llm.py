"""调用 OpenAI 兼容接口，整理项目草稿或生成周报纯文本。"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import httpx2
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from app.agent.textgen import TextAgentError, compose_prompt, run_text_agent
from app.core.db import append_llm_log
from app.core.logging_setup import log_llm_failure
from app.core.schemas import ExtractDraft
from app.core.session import SessionError
from app.core.settings import AI_SOURCE_AGENT, load_ai_source, load_settings, public_settings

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

DEFAULT_WEEKLY_REPORT_PROMPT = (
    "请根据提供的任务记录整理一份简洁、客观的周报摘要。"
    "只基于给定内容归纳，不要编造未提及的信息。"
)
PRIORITY_LABELS = {"high": "高优先级", "medium": "中优先级", "low": "低优先级"}
FILE_SOURCE_LABELS = {"created": "新建", "modified": "修改", "manual": "手动关联"}
UNASSIGNED_PROJECT_NAME = "无项目"


class LLMError(Exception):
    pass


def _client() -> tuple[OpenAI, dict[str, Any], httpx2.Client]:
    settings = load_settings()
    if not (settings["llm_base_url"] and settings["llm_api_key"] and settings["llm_model"]):
        raise LLMError("还没有配置 LLM，请先到设置页填写接口信息")
    local = any(host in settings["llm_base_url"] for host in ("localhost", "127.0.0.1"))
    http_client = httpx2.Client(timeout=60.0, trust_env=not local)
    try:
        client = OpenAI(
            base_url=settings["llm_base_url"],
            api_key=settings["llm_api_key"],
            http_client=http_client,
        )
    except Exception:
        http_client.close()
        raise
    return client, settings, http_client


def vision_unsupported_detail(status: dict[str, Any]) -> str:
    """当前生成方式不能读图时给用户的提示。"""
    if status["ai_source"] == AI_SOURCE_AGENT:
        return f"{status['ai_label']} 当前不可用：{status['ai_note'] or '请到设置里重新选择'}"
    return "当前模型不支持图片，请改用文字，或在设置里勾选支持图片的模型"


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


def _record_llm_log_if_ready(
    settings: dict[str, Any] | None,
    status: str,
    error_summary: str = "",
) -> None:
    if settings is None:
        return
    _safe_record_llm_log(settings, status, error_summary)


def _parse_data_url(url: str) -> tuple[str, str] | None:
    head, _, data = url.partition(",")
    if not head.startswith("data:") or ";base64" not in head or not data:
        return None
    return head[len("data:") :].split(";", 1)[0], data


def _flatten_messages(
    messages: list[dict[str, Any]],
) -> tuple[str, str, list[tuple[str, str]]]:
    """把对话消息拆成任务说明、材料文本和截图，供本机 Agent 使用。"""
    system_parts: list[str] = []
    user_parts: list[str] = []
    images: list[tuple[str, str]] = []
    for message in messages:
        content = message.get("content")
        target = system_parts if message.get("role") == "system" else user_parts
        if not isinstance(content, list):
            target.append(str(content or ""))
            continue
        for part in content:
            kind = part.get("type")
            if kind == "text":
                target.append(str(part.get("text") or ""))
            elif kind == "image_url":
                parsed = _parse_data_url(str((part.get("image_url") or {}).get("url") or ""))
                if parsed is not None:
                    images.append(parsed)
    return "\n".join(system_parts), "\n\n".join(user_parts), images


def _safe_record_agent_log(agent_id: str, model: str, status: str) -> None:
    try:
        append_llm_log(f"agent:{agent_id}", model, status, "")
    except SessionError:
        return


def _complete_via_agent(
    messages: list[dict[str, Any]],
    source: dict[str, str],
    error_prefix: str,
) -> str:
    agent_id = source["ai_agent_id"]
    model = source["ai_agent_model"]
    system, material, images = _flatten_messages(messages)
    try:
        content = run_text_agent(
            agent_id,
            compose_prompt(system, material),
            images,
            model,
            source["ai_agent_effort"],
        )
    except TextAgentError as exc:
        log_llm_failure("text_agent_failed")
        _safe_record_agent_log(agent_id, model, "error")
        raise LLMError(f"{error_prefix}：{exc.detail}") from exc
    _safe_record_agent_log(agent_id, model, "ok")
    return content


def complete_text(
    messages: list[dict[str, Any]],
    *,
    error_prefix: str = "识别失败",
) -> str:
    source = load_ai_source()
    if source["ai_source"] == AI_SOURCE_AGENT:
        return _complete_via_agent(messages, source, error_prefix)
    settings: dict[str, Any] | None = None
    http_client: httpx2.Client | None = None
    try:
        client, settings, http_client = _client()
        response = client.chat.completions.create(
            model=settings["llm_model"],
            messages=messages,
            temperature=0.2,
        )
        content = response.choices[0].message.content or ""
    except APITimeoutError as exc:
        log_llm_failure("llm_request_timeout")
        _record_llm_log_if_ready(settings, "timeout", "timeout")
        raise LLMError(f"{error_prefix}：请求超时") from exc
    except APIStatusError as exc:
        status_code = int(exc.status_code)
        log_llm_failure("llm_request_failed", status_code)
        _record_llm_log_if_ready(settings, str(status_code), f"status={status_code}")
        raise LLMError(f"{error_prefix}：模型服务返回错误") from exc
    except APIConnectionError as exc:
        log_llm_failure("llm_request_failed")
        _record_llm_log_if_ready(settings, "connection_error", "connection_error")
        raise LLMError(f"{error_prefix}：无法连接模型服务") from exc
    except LLMError:
        raise
    except Exception as exc:
        log_llm_failure("llm_request_failed")
        _record_llm_log_if_ready(settings, "error", type(exc).__name__)
        raise LLMError(f"{error_prefix}：模型请求失败") from exc
    finally:
        if http_client is not None:
            http_client.close()
    _record_llm_log_if_ready(settings, "ok", "")
    return content


def complete_json(messages: list[dict[str, Any]]) -> str:
    return complete_text(messages, error_prefix="识别失败")


def extract_from_text(
    text: str,
    today: date,
    project_names: list[str],
    images: list[tuple[str, str]] | None = None,
) -> ExtractDraft:
    images = images or []
    if not text.strip() and not images:
        raise LLMError("请先输入文字、图片或文档")
    status = public_settings()
    if images and not status["ai_supports_vision"]:
        raise LLMError(vision_unsupported_detail(status))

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


def _priority_label(priority: str) -> str:
    return PRIORITY_LABELS.get(priority, PRIORITY_LABELS["medium"])


def _task_line(task: dict[str, Any], *, with_date: bool) -> str:
    title = str(task.get("title") or "").strip()
    label = _priority_label(str(task.get("priority") or "medium"))
    prefix = ""
    if with_date:
        day = str(task.get("completed_date") or task.get("completed_at") or "")[:10]
        if day:
            prefix = f"{day} "
    line = f"- {prefix}{title}（{label}）"
    detail = str(task.get("detail") or "").strip()
    if detail:
        line += f"\n  {detail}"
    line += _task_files_text(task.get("files") or [])
    return line


def _source_label(source: str) -> str:
    return FILE_SOURCE_LABELS.get(source, FILE_SOURCE_LABELS["manual"])


def _indented(text: str, spaces: int) -> str:
    pad = " " * spaces
    return "\n".join(f"{pad}{line}" for line in text.splitlines() if line.strip())


def _task_files_text(files: list[dict[str, Any]]) -> str:
    """任务关联文件：只写文件名；用户勾选读取内容的再附上摘录。"""
    if not files:
        return ""
    names = "、".join(
        f"{item.get('name') or ''}（{_source_label(str(item.get('source') or ''))}）"
        for item in files
    )
    text = f"\n  相关文件：{names}"
    for item in files:
        content = str(item.get("content") or "").strip()
        if content:
            text += f"\n  文件摘录《{item.get('name') or ''}》：\n{_indented(content, 4)}"
    return text


def _file_line(item: dict[str, Any]) -> str:
    day = str(item.get("date") or "")[:10]
    prefix = f"{day} " if day else ""
    line = f"- {prefix}{item.get('name') or ''}（{_source_label(str(item.get('kind') or ''))}）"
    content = str(item.get("content") or "").strip()
    if content:
        line += f"\n  文件摘录：\n{_indented(content, 4)}"
    return line


def _group_by_project(tasks: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for task in tasks:
        name = str(task.get("project_name") or "").strip() or UNASSIGNED_PROJECT_NAME
        if name not in groups:
            groups[name] = []
            order.append(name)
        groups[name].append(task)
    return [(name, groups[name]) for name in order]


def _commit_line(commit: dict[str, Any]) -> str:
    short_hash = str(commit.get("short_hash") or commit.get("hash") or "")[:7]
    day = str(commit.get("date") or "")[:10]
    subject = str(commit.get("subject") or "").strip() or "（无提交说明）"
    prefix = f"{day} " if day else ""
    line = f"- {prefix}{short_hash} {subject}".strip()
    body = str(commit.get("body") or "").strip()
    if body:
        line += f"\n  {body}"
    summary = str(commit.get("files_summary") or "").strip()
    if summary:
        line += f"\n  改动文件：{summary}"
    return line


def _group_named(
    items: list[dict[str, Any]] | None,
) -> list[tuple[str, list[dict[str, Any]]]]:
    """按 project_name 分组，保持出现顺序；缺名字的归入“无项目”。"""
    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for item in items or []:
        name = str(item.get("project_name") or "").strip() or UNASSIGNED_PROJECT_NAME
        if name not in groups:
            groups[name] = []
            order.append(name)
        groups[name].append(item)
    return [(name, groups[name]) for name in order]


def _records_title(show_git: bool, show_files: bool) -> str:
    extras = []
    if show_git:
        extras.append("Git 提交")
    if show_files:
        extras.append("相关文件")
    if not extras:
        return "已完成任务："
    if len(extras) == 1:
        return f"已完成任务与 {extras[0]}："
    return "已完成任务、" + "与".join(extras) + "："


def format_task_records(
    tasks: list[dict[str, Any]],
    incomplete_tasks: list[dict[str, Any]] | None = None,
    git_commits: list[dict[str, Any]] | None = None,
    folder_files: list[dict[str, Any]] | None = None,
) -> str:
    lines: list[str] = []
    show_git = git_commits is not None
    show_files = folder_files is not None
    task_groups = dict(_group_by_project(tasks))
    git_groups = dict(_group_named(git_commits))
    file_groups = dict(_group_named(folder_files))
    order: list[str] = [name for name, _items in _group_by_project(tasks)]
    for name in [*git_groups, *file_groups]:
        if name not in order:
            order.append(name)

    lines.append(_records_title(show_git, show_files))
    if not order:
        lines.append("（无）")
    for name in order:
        lines.append(f"【{name}】")
        project_tasks = task_groups.get(name) or []
        if project_tasks:
            lines.append("已完成任务：")
            for task in project_tasks:
                lines.append(_task_line(task, with_date=True))
        elif show_git or show_files:
            lines.append("已完成任务：")
            lines.append("（无）")
        if show_git:
            lines.append("Git 提交：")
            project_commits = git_groups.get(name) or []
            lines.extend(_commit_line(item) for item in project_commits)
            if not project_commits:
                lines.append("（无）")
        if show_files:
            lines.append("相关文件：")
            project_files = file_groups.get(name) or []
            lines.extend(_file_line(item) for item in project_files)
            if not project_files:
                lines.append("（无）")
    if incomplete_tasks is not None:
        lines.append("")
        lines.append("未完成任务（参考）：")
        if incomplete_tasks:
            for name, items in _group_by_project(incomplete_tasks):
                lines.append(f"【{name}】")
                for task in items:
                    lines.append(_task_line(task, with_date=False))
        else:
            lines.append("（无）")
    return "\n".join(lines).strip() + "\n"


def format_plain_report(
    tasks: list[dict[str, Any]],
    incomplete_tasks: list[dict[str, Any]] | None = None,
    git_commits: list[dict[str, Any]] | None = None,
    folder_files: list[dict[str, Any]] | None = None,
) -> str:
    if git_commits is None and folder_files is None:
        return _format_task_records_legacy(tasks, incomplete_tasks)
    return format_task_records(tasks, incomplete_tasks, git_commits, folder_files)


def _format_task_records_legacy(
    tasks: list[dict[str, Any]],
    incomplete_tasks: list[dict[str, Any]] | None = None,
) -> str:
    lines = ["已完成任务："]
    if tasks:
        for name, items in _group_by_project(tasks):
            lines.append(f"【{name}】")
            for task in items:
                lines.append(_task_line(task, with_date=True))
    else:
        lines.append("（无）")
    if incomplete_tasks is not None:
        lines.append("")
        lines.append("未完成任务（参考）：")
        if incomplete_tasks:
            for name, items in _group_by_project(incomplete_tasks):
                lines.append(f"【{name}】")
                for task in items:
                    lines.append(_task_line(task, with_date=False))
        else:
            lines.append("（无）")
    return "\n".join(lines).strip() + "\n"


def weekly_report_system_prompt(prompt: str) -> str:
    text = str(prompt or "").strip()
    if text:
        return text
    return DEFAULT_WEEKLY_REPORT_PROMPT


def generate_weekly_report(
    tasks: list[dict[str, Any]],
    prompt: str,
    incomplete_tasks: list[dict[str, Any]] | None = None,
    git_commits: list[dict[str, Any]] | None = None,
    folder_files: list[dict[str, Any]] | None = None,
) -> str:
    material = format_plain_report(tasks, incomplete_tasks, git_commits, folder_files)
    messages = [
        {"role": "system", "content": weekly_report_system_prompt(prompt)},
        {"role": "user", "content": material},
    ]
    content = complete_text(messages, error_prefix="生成失败").strip()
    if not content:
        raise LLMError("生成失败：模型返回为空")
    return content
