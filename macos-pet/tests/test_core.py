"""Unit & integration tests for macos-pet core layers and CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ai_providers import AIProvider, AIService, extract_json_object
from core.config import ConfigManager, detect_local_agents
from core.store import TaskStore


class FakeAIProvider(AIProvider):
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []

    def complete(self, prompt: str, *, timeout: int = 45) -> str:
        self.prompts.append(prompt)
        return self.reply


class TestMacosPetCore(unittest.TestCase):
    def test_store_lifecycle_and_board_grouping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp))
            proj = store.create_project("核心迭代", "Q4 重点")
            self.assertEqual(proj["name"], "核心迭代")

            imp = store.import_draft_payload(
                {
                    "projects": [
                        {
                            "name": "核心迭代",
                            "summary": "",
                            "existing_id": proj["id"],
                            "tasks": [
                                {"title": "逾期项", "priority": "high", "due_date": "2026-12-20"},
                                {"title": "今日项", "priority": "medium", "due_date": "2026-12-24"},
                                {"title": "进行中项", "priority": "low", "due_date": None},
                                {"title": "未来项", "priority": "low", "due_date": "2026-12-30"},
                                {"title": "丢弃草稿", "priority": "low", "due_date": None},
                            ],
                        }
                    ]
                },
                status="draft",
            )
            self.assertEqual(imp["created_tasks"], 5)
            ids = imp["task_ids"]

            b0 = store.today_board("2026-12-24")
            self.assertEqual(b0["counts"]["drafts"], 5)
            self.assertTrue(b0["needs_reminder"])

            self.assertEqual(store.discard_drafts([ids[4]])["discarded"], 1)
            self.assertEqual(store.confirm_drafts(confirm_all=True)["confirmed"], 4)

            b1 = store.today_board("2026-12-24")
            self.assertEqual(b1["counts"]["drafts"], 0)
            self.assertEqual(b1["counts"]["overdue"], 1)
            self.assertEqual(b1["counts"]["due_today"], 1)
            self.assertEqual(b1["counts"]["in_progress"], 1)
            self.assertEqual(b1["counts"]["later"], 1)
            self.assertEqual(b1["counts"]["remaining"], 3)

            store.set_tasks_status([ids[1]], "done")
            weekly = store.weekly_report_data(
                preset="this-week",
                include_incomplete=True,
                today_override="2026-12-24",
            )
            self.assertGreaterEqual(len(weekly["done_tasks"]), 1)
            self.assertEqual(len(weekly["incomplete_tasks"]), 3)
            self.assertIn("【核心迭代】", weekly["plain_text"])

            # Deleting project keeps tasks unassigned
            self.assertTrue(store.delete_project(proj["id"]))
            b2 = store.today_board("2026-12-24")
            self.assertEqual(b2["counts"]["overdue"], 1)
            self.assertIsNone(b2["overdue"][0]["project_id"])

    def test_ai_service_with_mock_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp))
            cfg = ConfigManager(Path(tmp))
            fenced = '```json\n{"projects":[{"name":"API","summary":"接口","existing_id":null,"tasks":[{"title":"修登录","detail":"紧急","priority":"high","due_date":"2026-12-25"}]}]}\n```'
            provider = FakeAIProvider(fenced)
            ai = AIService(store, cfg, provider=provider)

            res = ai.extract_tasks("明天修好登录", status="draft", today_override="2026-12-24")
            self.assertEqual(res["imported"]["created_tasks"], 1)
            self.assertEqual(store.today_board("2026-12-24")["counts"]["drafts"], 1)

            store.confirm_drafts(confirm_all=True)
            store.set_tasks_status(res["imported"]["task_ids"], "done")
            ai_w = AIService(store, cfg, provider=FakeAIProvider("本周完成了登录接口修复。"))
            weekly = ai_w.polish_weekly(preset="this-week", today_override="2026-12-24")
            self.assertIn("登录接口修复", weekly["text"])

    def test_extract_json_object_variants(self) -> None:
        self.assertEqual(extract_json_object('prefix {"a": 1} suffix'), {"a": 1})
        self.assertEqual(extract_json_object('```json\n{"a": 2}\n```'), {"a": 2})

    def test_config_and_cli_integration(self) -> None:
        cli = ROOT / "cli" / "today_left_cli.py"
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, TODAY_LEFT_DATA_DIR=tmp)
            r1 = subprocess.run(
                [sys.executable, str(cli), "add", "--title", "CLI 测试", "--priority", "high", "--json"],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
            task = json.loads(r1.stdout)
            self.assertEqual(task["title"], "CLI 测试")

            r2 = subprocess.run(
                [sys.executable, str(cli), "config", "set", "openai_api_key", "sk-secret"],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
            self.assertEqual(r2.returncode, 0)

            r3 = subprocess.run(
                [sys.executable, str(cli), "config", "show"],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
            shown = json.loads(r3.stdout)
            self.assertEqual(shown["config"]["openai_api_key"], "***")

            detected = detect_local_agents(ConfigManager(Path(tmp)))
            self.assertIn("agents", detected)
            self.assertGreaterEqual(len(detected["agents"]), 4)


if __name__ == "__main__":
    unittest.main()
