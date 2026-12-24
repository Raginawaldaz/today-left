"""Pluggable AI provider layer (agy / OpenAI-compatible / Codex / Claude) and AI use-cases."""

from __future__ import annotations

import json
import re
import subprocess
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any

from .config import ConfigManager, find_cli_binary
from .models import local_today
from .store import TaskStore


class AIProvider(ABC):
    """Strategy interface for text completion backends."""

    @abstractmethod
    def complete(self, prompt: str, *, timeout: int = 45) -> str:
        raise NotImplementedError


class AgyCLIProvider(AIProvider):
    def __init__(self, model: str = "") -> None:
        self.model = model.strip()

    def complete(self, prompt: str, *, timeout: int = 45) -> str:
        agy_bin = find_cli_binary("agy")
        if not agy_bin:
            raise RuntimeError("未找到 agy CLI，可在设置中切换为其他 AI 引擎")
        cmd = [
            agy_bin,
            f"-p={prompt}",
            "--disable-slash-commands",
            f"--print-timeout={timeout}s",
            "--output-format=text",
        ]
        if self.model:
            cmd.append(f"--model={self.model}")
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 10)
        if res.returncode != 0:
            err = (res.stderr or res.stdout or "").strip()
            raise RuntimeError(f"AI 调用失败: {err[:160]}")
        out = res.stdout.strip()
        if not out:
            raise RuntimeError("AI 返回为空")
        return out


class OpenAICompatProvider(AIProvider):
    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key.strip()
        self.model = model.strip()

    def complete(self, prompt: str, *, timeout: int = 45) -> str:
        if not (self.base_url and self.model):
            raise RuntimeError("请先在设置中填写 openai_base_url 和 openai_model")
        url = f"{self.base_url}/chat/completions"
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"OpenAI 兼容接口返回错误 HTTP {exc.code}") from exc
        except Exception as exc:
            raise RuntimeError(f"无法连接 OpenAI 兼容接口: {exc}") from exc
        content = str(data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        if not content:
            raise RuntimeError("模型返回为空")
        return content


class CodexCLIProvider(AIProvider):
    def complete(self, prompt: str, *, timeout: int = 45) -> str:
        codex_bin = find_cli_binary("codex")
        if not codex_bin:
            raise RuntimeError("未找到 codex CLI")
        res = subprocess.run(
            [codex_bin, "exec", "--skip-git-repo-check", prompt],
            capture_output=True,
            text=True,
            timeout=timeout + 10,
        )
        if res.returncode != 0 or not res.stdout.strip():
            raise RuntimeError(f"codex 调用失败: {(res.stderr or res.stdout)[:160]}")
        return res.stdout.strip()


class ClaudeCLIProvider(AIProvider):
    def complete(self, prompt: str, *, timeout: int = 45) -> str:
        claude_bin = find_cli_binary("claude")
        if not claude_bin:
            raise RuntimeError("未找到 claude CLI")
        res = subprocess.run(
            [claude_bin, "-p", prompt, "--output-format", "text"],
            capture_output=True,
            text=True,
            timeout=timeout + 10,
        )
        if res.returncode != 0 or not res.stdout.strip():
            raise RuntimeError(f"claude 调用失败: {(res.stderr or res.stdout)[:160]}")
        return res.stdout.strip()


def get_provider(cfg: dict[str, Any]) -> AIProvider:
    provider_id = str(cfg.get("ai_provider") or "agy").strip().lower()
    if provider_id == "openai":
        return OpenAICompatProvider(
            base_url=str(cfg.get("openai_base_url") or ""),
            api_key=str(cfg.get("openai_api_key") or ""),
            model=str(cfg.get("openai_model") or ""),
        )
    if provider_id == "codex":
        return CodexCLIProvider()
    if provider_id == "claude":
        return ClaudeCLIProvider()
    return AgyCLIProvider(model=str(cfg.get("agy_model") or ""))


def extract_json_object(text: str) -> dict[str, Any]:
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
        raise ValueError("AI 返回格式不是 JSON 对象")
    return data


class AIService:
    """High-level AI workflows: task extraction, weekly polishing, and reminder advice."""

    def __init__(
        self,
        store: TaskStore,
        config_manager: ConfigManager,
        provider: AIProvider | None = None,
    ) -> None:
        self.store = store
        self.config_manager = config_manager
        self._explicit_provider = provider

    def _provider(self) -> AIProvider:
        if self._explicit_provider is not None:
            return self._explicit_provider
        return get_provider(self.config_manager.load())

    def extract_tasks(self, text: str, *, status: str = "draft", today_override: str | None = None) -> dict[str, Any]:
        clean = text.strip()
        if not clean:
            raise ValueError("请输入需要整理的文字内容")
        projects = self.store.list_projects(include_archived=True)
        proj_lines = [f"- id={p['id']} name={p['name']}" for p in projects]
        proj_block = "\n".join(proj_lines) if proj_lines else "（暂无已有项目）"
        today_str = local_today(today_override).isoformat()
        prompt = (
            "你是工作清单助手。请把用户输入整理成项目和待办，只返回纯 JSON，不要任何解释或 Markdown。\n"
            '格式：{"projects":[{"name":"","summary":"","existing_id":null,"tasks":[{"title":"","detail":"","priority":"medium","due_date":null}]}]}\n'
            "规则：\n"
            "- priority 只能是 high、medium、low\n"
            "- due_date 用 YYYY-MM-DD；原文没有提到日期就填 null，不要猜测\n"
            "- 相对日期按给定的今天来换算\n"
            "- 若能归入已有项目，name 必须与已有项目名完全一致，并填上对应 existing_id\n"
            "- 没有明确项目时，用一个简短项目名概括\n\n"
            f"今天是：{today_str}\n"
            f"已有项目：\n{proj_block}\n\n"
            f"用户输入：\n{clean}"
        )
        raw = self._provider().complete(prompt, timeout=45)
        parsed = extract_json_object(raw)
        imported = self.store.import_draft_payload(parsed, status=status)
        return {"imported": imported, "parsed": parsed}

    def polish_weekly(
        self,
        *,
        preset: str = "this-week",
        start: str | None = None,
        end: str | None = None,
        include_incomplete: bool = False,
        today_override: str | None = None,
    ) -> dict[str, Any]:
        data = self.store.weekly_report_data(
            preset=preset,
            start=start,
            end=end,
            include_incomplete=include_incomplete,
            today_override=today_override,
        )
        if not data["done_tasks"] and not data["incomplete_tasks"]:
            return {
                "range": data["range"],
                "text": "该时间范围内暂无任务记录。\n",
                "suggested_filename": data["suggested_filename"],
            }
        cfg_prompt = str(self.config_manager.load().get("weekly_report_prompt") or "").strip()
        custom_prompt = (data.get("weekly_report_prompt") or "").strip() or cfg_prompt
        sys_rule = (
            custom_prompt
            if custom_prompt
            else "请根据提供的任务记录整理一份简洁、专业、分项目归纳的中文周报摘要，只输出周报正文，不要寒暄，不要编造未提及的信息。"
        )
        prompt = f"{sys_rule}\n\n任务记录如下：\n{data['plain_text']}"
        ai_text = self._provider().complete(prompt, timeout=45)
        return {
            "range": data["range"],
            "text": ai_text.strip() + "\n",
            "suggested_filename": data["suggested_filename"],
        }

    def generate_reminder_advice(self, board: dict[str, Any]) -> str | None:
        try:
            compact = {
                "today": board["today"],
                "drafts": [{"title": t["title"], "priority": t["priority"], "due": t["due_date"]} for t in board["drafts"][:5]],
                "overdue": [{"title": t["title"], "priority": t["priority"], "due": t["due_date"]} for t in board["overdue"][:5]],
                "due_today": [{"title": t["title"], "priority": t["priority"]} for t in board["due_today"][:5]],
                "in_progress": [{"title": t["title"], "priority": t["priority"]} for t in board["in_progress"][:5]],
            }
            prompt = (
                "你是桌面小羊助手。根据以下待办 JSON，用 1-2 句简洁中文（不超过 80 字）给出此刻最该先做的行动建议，语气可爱温和但重点清晰，不要 Markdown：\n"
                + json.dumps(compact, ensure_ascii=False)
            )
            return self._provider().complete(prompt, timeout=20).strip()
        except Exception:
            return None
