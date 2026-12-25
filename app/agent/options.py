"""各 Agent 已核实的模型、思考强度和执行模式选项，以及列表缓存。"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
from typing import Any

from app.agent.cli_harness import CREATE_NO_WINDOW, WINDOWS_PLATFORM
from app.agent.harness import MODE_AGENT, MODE_ASK, MODE_PLAN, RunOptions
from app.agent.registry import get_harness
from app.core.logging_setup import get_logger

LIST_TIMEOUT_S = 20
MAX_CHOICE_CHARS = 80
FOLLOW_DEFAULT = ""
CHOICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:+-]*$")
WORKBUDDY_MODELS_RE = re.compile(
    r"Currently supported:\s*\(([^)]+)\)",
    re.IGNORECASE,
)
CURSOR_MODEL_RE = re.compile(r"^(\S+)\s+-\s+(.+)$")

EFFORT_LABELS = {
    "none": "关闭",
    "off": "关闭",
    "minimal": "最低",
    "low": "低",
    "medium": "中",
    "high": "高",
    "xhigh": "很高",
    "max": "最高",
}
MODE_LABELS = {
    MODE_AGENT: "Agent",
    MODE_PLAN: "Plan",
    MODE_ASK: "Ask",
}

_CACHE_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, list[dict[str, str]]] = {}


def list_run_choices(harness_id: str) -> dict[str, Any]:
    """返回指定 Agent 可选的模型、强度和模式；未知或不支持时给空列表。"""
    spec = capability(harness_id)
    if spec is None:
        return _empty_choices(harness_id)
    models = _cached_models(harness_id, spec)
    return {
        "ok": True,
        "harness_id": harness_id,
        "models": models,
        "efforts": [_choice(item, EFFORT_LABELS.get(item, item)) for item in spec["efforts"]],
        "modes": [_choice(item, MODE_LABELS.get(item, item)) for item in spec["modes"]],
    }


def sanitize_run_options(
    harness_id: str,
    model: str = "",
    effort: str = "",
    mode: str = "",
) -> RunOptions:
    """丢掉不在当前选项里的值；模式非法时回到 Agent。"""
    spec = capability(harness_id)
    if spec is None:
        return RunOptions()
    choices = list_run_choices(harness_id)
    clean_model = _keep_if_listed(model, [item["id"] for item in choices["models"]])
    clean_effort = _keep_if_listed(effort, list(spec["efforts"]))
    clean_mode = _keep_mode(mode, spec["modes"])
    return RunOptions(model=clean_model, effort=clean_effort, mode=clean_mode)


def capability(harness_id: str) -> dict[str, tuple[str, ...] | str] | None:
    """返回已核实 Agent 的强度、模式和模型来源；未核实则返回 None。"""
    return _CAPABILITIES.get(str(harness_id or "").strip())


def clear_model_cache_for_tests() -> None:
    """测试前清空模型列表缓存。"""
    with _CACHE_LOCK:
        _MODEL_CACHE.clear()


def parse_agy_models(text: str) -> list[dict[str, str]]:
    """解析 `agy models` 的 id 与显示名。"""
    items: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.lower().startswith("fetching"):
            continue
        model_id, name = _split_agy_line(line)
        if model_id:
            items.append(_choice(model_id, name or model_id))
    return items


def parse_pi_models(text: str) -> list[dict[str, str]]:
    """解析 `pi --list-models` 表格，模型 id 写成 provider/model。"""
    items: list[dict[str, str]] = []
    for raw in text.splitlines():
        parts = raw.split()
        if len(parts) < 2 or parts[0] == "provider":
            continue
        model_id = f"{parts[0]}/{parts[1]}"
        if _valid_choice(model_id):
            items.append(_choice(model_id, parts[1]))
    return items


def parse_cursor_models(text: str) -> list[dict[str, str]]:
    """解析 Cursor `--list-models` 的 id 与显示名。"""
    items: list[dict[str, str]] = []
    for raw in text.splitlines():
        parsed = _parse_cursor_line(raw.strip())
        if parsed is not None:
            items.append(parsed)
    return items


def parse_workbuddy_models(text: str) -> list[dict[str, str]]:
    """从 CodeBuddy `--help` 里取出当前支持的模型 id。"""
    match = WORKBUDDY_MODELS_RE.search(text)
    if match is None:
        return []
    items: list[dict[str, str]] = []
    for part in match.group(1).split(","):
        model_id = part.strip()
        if _valid_choice(model_id):
            items.append(_choice(model_id, model_id))
    return items


def parse_opencode_models(text: str) -> list[dict[str, str]]:
    """解析 `opencode models` 每行的 provider/model。"""
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        parts = raw.split()
        model_id = parts[0] if len(parts) == 1 else ""
        if "/" not in model_id or model_id in seen or not _valid_choice(model_id):
            continue
        seen.add(model_id)
        items.append(_choice(model_id, model_id))
    return items


def _cached_models(harness_id: str, spec: dict[str, tuple[str, ...] | str]) -> list[dict[str, str]]:
    with _CACHE_LOCK:
        cached = _MODEL_CACHE.get(harness_id)
        if cached is not None:
            return list(cached)
    models = _load_models(harness_id, spec)
    with _CACHE_LOCK:
        _MODEL_CACHE[harness_id] = list(models)
    return models


def _load_models(harness_id: str, spec: dict[str, tuple[str, ...] | str]) -> list[dict[str, str]]:
    source = str(spec.get("models") or "")
    if source == "claude":
        return [_choice("fable", "Fable"), _choice("opus", "Opus"), _choice("sonnet", "Sonnet")]
    if source == "copilot":
        return [_choice("auto", "auto")]
    harness = get_harness(harness_id)
    if harness is None:
        return []
    launch = harness.resolve_launch() if hasattr(harness, "resolve_launch") else None
    if not launch:
        return []
    env = harness.build_environment() if hasattr(harness, "build_environment") else None
    text = _run_list_command(launch, _list_args(source), env)
    return _parse_listed_models(source, text)


def _list_args(source: str) -> list[str]:
    if source == "agy":
        return ["models"]
    if source == "pi":
        return ["--list-models"]
    if source == "cursor":
        return ["--list-models"]
    if source == "workbuddy":
        return ["--help"]
    if source == "opencode":
        return ["models"]
    return []


def _parse_listed_models(source: str, text: str) -> list[dict[str, str]]:
    if source == "agy":
        return parse_agy_models(text)
    if source == "pi":
        return parse_pi_models(text)
    if source == "cursor":
        return parse_cursor_models(text)
    if source == "workbuddy":
        return parse_workbuddy_models(text)
    if source == "opencode":
        return parse_opencode_models(text)
    return []


def _run_list_command(
    launch: list[str],
    args: list[str],
    env: dict[str, str] | None,
) -> str:
    if not args:
        return ""
    kwargs: dict[str, Any] = {
        "args": [*launch, *args],
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": LIST_TIMEOUT_S,
        "shell": False,
        "check": False,
    }
    if env is not None:
        kwargs["env"] = env
    if sys.platform == WINDOWS_PLATFORM and CREATE_NO_WINDOW:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    try:
        completed = subprocess.run(**kwargs)
    except (OSError, subprocess.TimeoutExpired):
        get_logger().exception("agent_model_list_failed")
        return ""
    return f"{completed.stdout or ''}\n{completed.stderr or ''}"


def _keep_if_listed(value: str, allowed: list[str] | tuple[str, ...]) -> str:
    text = str(value or "").strip()
    if not text or text not in allowed:
        return FOLLOW_DEFAULT
    return text


def _keep_mode(value: str, allowed: tuple[str, ...]) -> str:
    text = str(value or "").strip() or MODE_AGENT
    if text not in allowed:
        return MODE_AGENT if MODE_AGENT in allowed else FOLLOW_DEFAULT
    return text


def _valid_choice(value: str) -> bool:
    text = str(value or "").strip()
    if not text or len(text) > MAX_CHOICE_CHARS:
        return False
    return bool(CHOICE_RE.match(text))


def _choice(item_id: str, name: str) -> dict[str, str]:
    return {"id": item_id, "name": name}


def _empty_choices(harness_id: str) -> dict[str, Any]:
    return {
        "ok": True,
        "harness_id": harness_id,
        "models": [],
        "efforts": [],
        "modes": [],
    }


def _split_agy_line(line: str) -> tuple[str, str]:
    if "\t" in line:
        model_id, name = line.split("\t", 1)
        model_id = model_id.strip()
        if _valid_choice(model_id):
            return model_id, name.strip()
        return "", ""
    parts = line.split(None, 1)
    model_id = parts[0]
    if not _valid_choice(model_id):
        return "", ""
    name = parts[1].strip() if len(parts) > 1 else model_id
    return model_id, name


def _parse_cursor_line(line: str) -> dict[str, str] | None:
    if not line or line.lower().startswith("available"):
        return None
    matched = CURSOR_MODEL_RE.match(line)
    if matched and _valid_choice(matched.group(1)):
        return _choice(matched.group(1), matched.group(2).strip())
    if _valid_choice(line):
        return _choice(line, line)
    return None


_CAPABILITIES: dict[str, dict[str, tuple[str, ...] | str]] = {
    "claude": {
        "models": "claude",
        "efforts": ("low", "medium", "high", "xhigh", "max"),
        "modes": (MODE_AGENT, MODE_PLAN),
    },
    "cursor": {
        "models": "cursor",
        "efforts": (),
        "modes": (MODE_AGENT, MODE_PLAN, MODE_ASK),
    },
    "agy": {
        "models": "agy",
        "efforts": ("none", "low", "medium", "high", "xhigh", "max"),
        "modes": (MODE_AGENT, MODE_PLAN),
    },
    "workbuddy": {
        "models": "workbuddy",
        "efforts": ("minimal", "low", "medium", "high", "xhigh", "max"),
        "modes": (MODE_AGENT, MODE_PLAN),
    },
    "pi": {
        "models": "pi",
        "efforts": ("off", "minimal", "low", "medium", "high", "xhigh", "max"),
        "modes": (MODE_AGENT, MODE_PLAN),
    },
    "opencode": {
        "models": "opencode",
        "efforts": (),
        "modes": (MODE_AGENT, MODE_PLAN),
    },
    "copilot": {
        "models": "copilot",
        "efforts": ("none", "minimal", "low", "medium", "high", "xhigh", "max"),
        "modes": (MODE_AGENT, MODE_PLAN),
    },
}
