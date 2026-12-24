"""Local JSON configuration management and auto-discovery of installed AI agents."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .models import default_data_dir

DEFAULT_CONFIG: dict[str, Any] = {
    "ai_provider": "agy",
    "agy_model": "",
    "openai_base_url": "",
    "openai_api_key": "",
    "openai_model": "",
    "reminder_times": ["11:30", "17:30"],
    "automation_backend": "launchd",
    "weekly_report_prompt": "",
}


def find_cli_binary(name: str, extra_paths: tuple[Path, ...] = ()) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "bin" / name,
        Path("/opt/homebrew/bin") / name,
        Path("/usr/local/bin") / name,
        *extra_paths,
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


class ConfigManager:
    """Reads and persists ~/.today-left/config.json."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or default_data_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @property
    def path(self) -> Path:
        return self.base_dir / "config.json"

    def load(self) -> dict[str, Any]:
        cfg = dict(DEFAULT_CONFIG)
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    cfg.update(raw)
            except (OSError, json.JSONDecodeError):
                pass
        else:
            self.path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return cfg

    def save(self, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = self.load()
        cfg.update(updates)
        self.path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return cfg

    def masked_view(self) -> dict[str, Any]:
        cfg = self.load()
        masked = dict(cfg)
        if masked.get("openai_api_key"):
            masked["openai_api_key"] = "***"
        return {"path": str(self.path), "config": masked}


def detect_local_agents(config_manager: ConfigManager | None = None) -> dict[str, Any]:
    cm = config_manager or ConfigManager()
    cfg = cm.load()

    agy_bin = find_cli_binary("agy")
    codex_bin = find_cli_binary("codex")
    claude_bin = find_cli_binary("claude")
    ollama_bin = find_cli_binary("ollama")

    agents: list[dict[str, Any]] = [
        {
            "id": "agy",
            "name": "Antigravity (agy)",
            "available": bool(agy_bin),
            "path": agy_bin or "",
            "note": "本机已登录即可直接用，无需额外 Key" if agy_bin else "未检测到 agy CLI",
        },
        {
            "id": "codex",
            "name": "Codex CLI",
            "available": bool(codex_bin),
            "path": codex_bin or "",
            "note": "本机已安装 Codex" if codex_bin else "未检测到 codex",
        },
        {
            "id": "claude",
            "name": "Claude Code",
            "available": bool(claude_bin),
            "path": claude_bin or "",
            "note": "本机已安装 Claude CLI" if claude_bin else "未检测到 claude",
        },
        {
            "id": "openai",
            "name": "自定义 OpenAI 兼容接口",
            "available": True,
            "path": ollama_bin or "",
            "note": "支持 OpenAI / DeepSeek / 通义千问 / 本地 Ollama",
        },
    ]

    plist_path = Path.home() / "Library" / "LaunchAgents" / "com.todayleft.reminder.plist"
    launchd_active = False
    try:
        r = subprocess.run(["launchctl", "list", "com.todayleft.reminder"], capture_output=True, text=True)
        launchd_active = r.returncode == 0
    except Exception:
        pass

    sidecar_dir = Path.home() / ".gemini" / "config" / "sidecars"
    sidecars_ready = (
        (sidecar_dir / "today-left-ai-reminder" / "sidecar.json").is_file()
        and (sidecar_dir / "today-left-weekly-ai" / "sidecar.json").is_file()
    )

    return {
        "agents": agents,
        "current_provider": str(cfg.get("ai_provider") or "agy"),
        "config": {
            "ai_provider": str(cfg.get("ai_provider") or "agy"),
            "agy_model": str(cfg.get("agy_model") or ""),
            "openai_base_url": str(cfg.get("openai_base_url") or ""),
            "openai_api_key_set": bool(str(cfg.get("openai_api_key") or "").strip()),
            "openai_model": str(cfg.get("openai_model") or ""),
            "reminder_times": cfg.get("reminder_times") or ["11:30", "17:30"],
            "automation_backend": str(cfg.get("automation_backend") or "launchd"),
            "weekly_report_prompt": str(cfg.get("weekly_report_prompt") or ""),
        },
        "automations": {
            "launchd_installed": plist_path.is_file(),
            "launchd_active": launchd_active,
            "antigravity_sidecars_ready": sidecars_ready,
        },
    }
