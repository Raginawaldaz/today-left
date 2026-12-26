"""桌宠派发：登录校验、工作目录解析、组装 prompt 后交给运行器。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

from app.core import db
from app.agent.file_changes import FileChange
from app.agent.harness import MODE_AGENT, RunOptions
from app.agent.job import (
    cancel_job,
    clear_task_jobs,
    job_snapshot,
    open_recorded_session,
    start_job,
    task_jobs_snapshot,
)
from app.agent.options import capability, list_run_choices, sanitize_run_options
from app.agent.registry import default_harness_id, get_harness, list_harnesses
from app.agent.session_publish import clip_session_title
from app.pet.service import PetAccessError, _call_store, split_quick_text
from app.pet.window import pet_agent_id, pet_agent_run, set_pet_agent_id, set_pet_agent_run
from app.core.session import is_logged_in

PROMPT_LIMIT = 4000
PROMPT_RULE = "请在当前工作目录完成这件事。结束后用简短中文汇报做了什么。"
NEED_WORKDIR = "请选择工作目录"
INVALID_WORKDIR = "工作目录不存在"
EMPTY_PROMPT = "请输入要交给 Agent 的内容"
TASK_MISSING = "任务不存在"


def agent_status() -> dict[str, Any]:
    """返回可用 harness 与当前任务状态；未登录时不暴露任务内容。"""
    logged_in = is_logged_in()
    if not logged_in:
        cancel_job()
        clear_task_jobs()
    harnesses = [
        {
            "id": item.harness_id,
            "name": item.display_name,
            "available": item.available,
            "note": item.note,
            "install_hint": item.install_hint,
        }
        for item in list_harnesses()
    ]
    payload: dict[str, Any] = {
        "ok": True,
        "logged_in": logged_in,
        "harnesses": harnesses,
        "default_harness_id": default_harness_id(),
        "selected_harness_id": selected_harness_id(harnesses),
        "selected_run": selected_run_options(selected_harness_id(harnesses)),
        "job": job_snapshot() if logged_in else _empty_job(),
        "task_jobs": task_jobs_snapshot() if logged_in else {},
    }
    if not logged_in:
        payload["detail"] = "请先登录"
    return payload


def prepare_task(task_id: int) -> dict[str, Any]:
    """解析任务默认工作目录，并返回确认框可编辑的提示词。"""

    def load() -> dict[str, Any]:
        task = db.get_task(int(task_id))
        if task is None:
            raise PetAccessError(TASK_MISSING)
        cwd = _project_repo_dir(_optional_project_id(task.get("project_id")))
        return {
            "ok": True,
            "task_id": int(task["id"]),
            "title": str(task["title"]),
            "cwd": cwd or "",
            "need_workdir": not bool(cwd),
            "prompt": build_task_user_prompt(task),
        }

    return _safe_store(load)


def dispatch_task(
    task_id: int,
    harness_id: str = "",
    cwd: str = "",
    prompt: str = "",
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把已有任务交给指定 harness；可带上确认框改过的提示词。"""

    def load() -> dict[str, Any]:
        task = db.get_task(int(task_id))
        if task is None:
            raise PetAccessError(TASK_MISSING)
        if str(cwd or "").strip():
            workdir = _resolve_workdir(cwd)
            if not workdir:
                return {"ok": False, "detail": INVALID_WORKDIR}
        else:
            workdir = _project_repo_dir(_optional_project_id(task.get("project_id")))
        if not workdir:
            return {"ok": False, "need_workdir": True, "detail": NEED_WORKDIR}
        run_prompt, error = _resolve_task_prompt(task, prompt)
        if error:
            return error
        chosen = resolve_harness_id(harness_id)
        started = start_job(
            chosen,
            run_prompt,
            workdir,
            int(task["id"]),
            _with_session_title(
                resolve_run_options(chosen, options),
                str(task.get("title") or ""),
            ),
            on_files=_record_task_files,
        )
        started["cwd"] = workdir
        return started

    return _safe_store(load)


def dispatch_prompt(
    text: str,
    cwd: str,
    harness_id: str = "",
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把临时指令交给指定 harness；校验通过后立刻记成今日任务。"""
    clean = str(text or "").strip()
    if not clean:
        return {"ok": False, "detail": EMPTY_PROMPT}
    if len(clean) > PROMPT_LIMIT:
        return {"ok": False, "detail": "内容过长"}

    def load() -> dict[str, Any]:
        if not str(cwd or "").strip():
            return {"ok": False, "need_workdir": True, "detail": NEED_WORKDIR}
        workdir = _resolve_workdir(cwd)
        if not workdir:
            return {"ok": False, "detail": INVALID_WORKDIR}
        prompt = wrap_user_prompt(clean)
        chosen = resolve_harness_id(harness_id)
        task_id = _record_prompt_open(clean)
        started = start_job(
            chosen,
            prompt,
            workdir,
            task_id,
            options=_with_session_title(resolve_run_options(chosen, options), clean),
            on_success=lambda _result, recorded=task_id: _mark_prompt_done(recorded),
            on_files=_record_task_files,
        )
        if not started.get("ok"):
            db.delete_task(task_id)
        started["cwd"] = workdir
        return started

    return _safe_store(load)


def _record_prompt_open(text: str) -> int:
    """把临时指令记成今天未完成的任务，返回任务 id。"""
    title, detail = split_quick_text(text)
    created = db.create_task(title, detail, None, "medium", date.today())
    return int(created["id"])


def _mark_prompt_done(task_id: int) -> int | None:
    """临时指令成功后把已记下的任务标成完成；已退出登录则跳过。"""

    def write() -> int | None:
        done = db.update_task(int(task_id), {"status": "done"})
        if done is None:
            return None
        return int(done["id"])

    try:
        return _call_store(write)
    except PetAccessError:
        return None


def _record_task_files(task_id: int, changes: list[FileChange]) -> None:
    """把这次执行新建、修改的文件记到任务上；已退出登录则跳过。"""

    def write() -> None:
        for change in changes:
            db.add_task_file(int(task_id), change.path, change.source)

    try:
        _call_store(write)
    except PetAccessError:
        return


def select_harness(harness_id: str) -> dict[str, Any]:
    """记住今日卡片选中的 Agent。"""
    wanted = str(harness_id or "").strip()
    if get_harness(wanted) is None:
        return {"ok": False, "detail": "没有这个 Agent"}
    saved = set_pet_agent_id(wanted)
    return {
        "ok": True,
        "selected_harness_id": saved,
        "selected_run": selected_run_options(saved),
    }


def agent_run_choices(harness_id: str) -> dict[str, Any]:
    """返回该 Agent 的模型、强度、模式选项和上次选择。"""
    wanted = str(harness_id or "").strip() or selected_harness_id()
    if get_harness(wanted) is None:
        return {"ok": False, "detail": "没有这个 Agent"}
    payload = list_run_choices(wanted)
    payload["selected"] = selected_run_options(wanted)
    return payload


def select_run_options(
    harness_id: str,
    model: str = "",
    effort: str = "",
    mode: str = "",
) -> dict[str, Any]:
    """记住该 Agent 的模型、强度和模式。"""
    wanted = str(harness_id or "").strip()
    if get_harness(wanted) is None:
        return {"ok": False, "detail": "没有这个 Agent"}
    chosen = sanitize_run_options(wanted, model, effort, mode)
    saved = set_pet_agent_run(wanted, chosen.model, chosen.effort, chosen.mode)
    return {"ok": True, "selected_run": saved}


def selected_run_options(harness_id: str) -> dict[str, str]:
    """读取该 Agent 上次保存的运行选项；这里不拉模型列表，避免拖慢卡片轮询。"""
    saved = pet_agent_run(harness_id)
    spec = capability(harness_id)
    if spec is None:
        return {"model": "", "effort": "", "mode": MODE_AGENT}
    effort = saved.get("effort", "")
    if effort not in spec["efforts"]:
        effort = ""
    mode = saved.get("mode", "") or MODE_AGENT
    if mode not in spec["modes"]:
        mode = MODE_AGENT
    return {
        "model": saved.get("model", ""),
        "effort": effort,
        "mode": mode,
    }


def resolve_run_options(harness_id: str, raw: object) -> RunOptions:
    """派发时优先用请求里的选项，否则用已保存选项。"""
    payload = raw if isinstance(raw, dict) else None
    if payload is None:
        saved = selected_run_options(harness_id)
        return sanitize_run_options(
            harness_id,
            saved["model"],
            saved["effort"],
            saved["mode"],
        )
    chosen = sanitize_run_options(
        harness_id,
        str(payload.get("model") or ""),
        str(payload.get("effort") or ""),
        str(payload.get("mode") or ""),
    )
    set_pet_agent_run(harness_id, chosen.model, chosen.effort, chosen.mode)
    return chosen


def selected_harness_id(harnesses: list[dict[str, Any]] | None = None) -> str:
    """优先返回上次选中且仍可用的 Agent，否则回退到默认项。"""
    items = harnesses
    if items is None:
        items = [
            {
                "id": item.harness_id,
                "available": item.available,
            }
            for item in list_harnesses()
        ]
    saved = pet_agent_id()
    if saved and any(item["id"] == saved and item["available"] for item in items):
        return saved
    return default_harness_id()


def resolve_harness_id(harness_id: str) -> str:
    """派发时使用指定 id；空值时用已保存或默认 Agent。"""
    wanted = str(harness_id or "").strip()
    if wanted:
        return wanted
    return selected_harness_id()


def cancel_agent() -> dict[str, Any]:
    """取消当前任务；未登录也可停掉残留进程。"""
    return cancel_job()


def open_agent_session(task_id: int | None = None) -> dict[str, Any]:
    """在对应 Agent 界面打开桌宠刚记下的会话。"""
    if not is_logged_in():
        return {"ok": False, "detail": "请先登录", "logged_in": False}
    wanted: int | None
    try:
        wanted = None if task_id is None else int(task_id)
    except (TypeError, ValueError):
        return {"ok": False, "detail": "任务无效"}
    return open_recorded_session(wanted)


def _with_session_title(options: RunOptions, title: str) -> RunOptions:
    return replace(options, session_title=clip_session_title(title))


def wrap_user_prompt(text: str) -> str:
    """给用户提示词加上当前工作目录执行规则。"""
    return f"{PROMPT_RULE}\n\n{text}"


def build_task_user_prompt(task: dict[str, Any]) -> str:
    """组装确认框预填内容：标题、备注和项目名。"""
    lines = [f"任务：{str(task.get('title') or '').strip()}"]
    detail = str(task.get("detail") or "").strip()
    if detail:
        lines.append(f"备注：{detail}")
    project_name = str(task.get("project_name") or "").strip()
    if project_name:
        lines.append(f"项目：{project_name}")
    return "\n".join(lines)


def build_task_prompt(task: dict[str, Any]) -> str:
    """用任务标题、备注和项目名组装完整执行说明。"""
    return wrap_user_prompt(build_task_user_prompt(task))


def _resolve_task_prompt(
    task: dict[str, Any],
    prompt: str,
) -> tuple[str, dict[str, Any] | None]:
    """优先使用确认框改过的提示词；未传时按任务自动组装。"""
    raw = str(prompt or "")
    custom = raw.strip()
    if not raw:
        return build_task_prompt(task), None
    if not custom:
        return "", {"ok": False, "detail": EMPTY_PROMPT}
    if len(custom) > PROMPT_LIMIT:
        return "", {"ok": False, "detail": "内容过长"}
    return wrap_user_prompt(custom), None


def existing_directory(path: str) -> str | None:
    """路径是已存在目录时返回规范化字符串。"""
    text = str(path or "").strip()
    if not text:
        return None
    try:
        resolved = Path(text).expanduser().resolve()
    except OSError:
        return None
    if not resolved.is_dir():
        return None
    return str(resolved)


def _optional_project_id(value: object) -> int | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    return None


def _project_repo_dir(project_id: int | None) -> str | None:
    if project_id is None:
        return None
    project = db.get_project(int(project_id))
    if project is None:
        return None
    return existing_directory(str(project.get("git_repo_path") or ""))


def _resolve_workdir(cwd: str) -> str | None:
    if not str(cwd or "").strip():
        return None
    return existing_directory(cwd)


def _safe_store(action: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return _call_store(action)
    except PetAccessError as exc:
        return {"ok": False, "detail": exc.detail, "logged_in": False}
    except (TypeError, ValueError):
        return {"ok": False, "detail": "任务无效"}


def _empty_job() -> dict[str, Any]:
    return {
        "status": "idle",
        "harness_id": "",
        "harness_name": "",
        "progress": "",
        "tool_name": "",
        "result": "",
        "detail": "",
        "cwd": "",
        "task_id": None,
        "busy": False,
        "session_id": "",
        "session_title": "",
        "can_open_session": False,
    }
