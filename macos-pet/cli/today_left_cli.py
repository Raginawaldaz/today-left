#!/usr/bin/env python3
"""Thin CLI entrypoint for today-left local store, AI workflows, and macOS reminders."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Support running both from repo (macos-pet/cli/) and installed Skill (scripts/)
_HERE = Path(__file__).resolve().parent
for _candidate in (_HERE, _HERE.parent):
    if (_candidate / "core").is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from core.ai_providers import AIService
from core.config import ConfigManager, detect_local_agents
from core.reminder import ReminderService, notify_running_pet
from core.store import TaskStore


def _print_board_human(board: dict[str, Any]) -> None:
    c = board["counts"]
    print(f"日期: {board['today']} | 未确认草稿: {c['drafts']} | 今日还差: {c['remaining']} | 今日已完成: {c['done_today']}")
    sections = [
        ("待确认草稿", board["drafts"]),
        ("已逾期", board["overdue"]),
        ("今天到期", board["due_today"]),
        ("进行中", board["in_progress"]),
        ("以后", board["later"]),
        ("今天已完成", board["done_today"]),
    ]
    for label, items in sections:
        if not items:
            continue
        print(f"\n[{label}] ({len(items)})")
        for t in items:
            proj = f" [{t['project_name']}]" if t.get("project_name") else ""
            due = f" (截止 {t['due_date']})" if t.get("due_date") else ""
            print(f"  #{t['id']} [{t['priority']}]{proj} {t['title']}{due}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="today-left", description="today-left local CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_board = sub.add_parser("board", help="Show today's board")
    p_board.add_argument("--today", help="Override today date (YYYY-MM-DD)")
    p_board.add_argument("--json", action="store_true")

    p_proj = sub.add_parser("projects", help="Manage projects")
    p_proj_sub = p_proj.add_subparsers(dest="proj_cmd", required=True)
    p_pl = p_proj_sub.add_parser("list")
    p_pl.add_argument("--include-archived", action="store_true")
    p_pl.add_argument("--json", action="store_true")
    p_pc = p_proj_sub.add_parser("create")
    p_pc.add_argument("--name", required=True)
    p_pc.add_argument("--summary", default="")
    p_pc.add_argument("--json", action="store_true")
    p_pu = p_proj_sub.add_parser("update")
    p_pu.add_argument("id", type=int)
    p_pu.add_argument("--name")
    p_pu.add_argument("--summary")
    p_pu.add_argument("--archived", type=int, choices=[0, 1])
    p_pu.add_argument("--json", action="store_true")
    p_pd = p_proj_sub.add_parser("delete")
    p_pd.add_argument("id", type=int)
    p_pd.add_argument("--json", action="store_true")

    p_add = sub.add_parser("add", help="Add a task")
    p_add.add_argument("--title", required=True)
    p_add.add_argument("--detail", default="")
    p_add.add_argument("--project")
    p_add.add_argument("--priority", default="medium", choices=["high", "medium", "low"])
    p_add.add_argument("--due")
    p_add.add_argument("--status", default="todo", choices=["draft", "todo", "done"])
    p_add.add_argument("--json", action="store_true")

    p_imp = sub.add_parser("import-json", help="Import structured projects/tasks JSON")
    p_imp.add_argument("--file", help="JSON file path; omit to read from stdin")
    p_imp.add_argument("--status", default="draft", choices=["draft", "todo"])
    p_imp.add_argument("--json", action="store_true")

    p_conf = sub.add_parser("confirm", help="Confirm draft tasks into todo")
    p_conf.add_argument("ids", nargs="*", type=int)
    p_conf.add_argument("--all", action="store_true")
    p_conf.add_argument("--json", action="store_true")

    p_disc = sub.add_parser("discard", help="Discard draft tasks")
    p_disc.add_argument("ids", nargs="*", type=int)
    p_disc.add_argument("--all", action="store_true")
    p_disc.add_argument("--json", action="store_true")

    p_done = sub.add_parser("done", help="Mark tasks done")
    p_done.add_argument("ids", nargs="+", type=int)
    p_done.add_argument("--json", action="store_true")

    p_reopen = sub.add_parser("reopen", help="Reopen done tasks back to todo")
    p_reopen.add_argument("ids", nargs="+", type=int)
    p_reopen.add_argument("--json", action="store_true")

    p_upd = sub.add_parser("update", help="Update a task")
    p_upd.add_argument("id", type=int)
    p_upd.add_argument("--title")
    p_upd.add_argument("--detail")
    p_upd.add_argument("--priority", choices=["high", "medium", "low"])
    p_upd.add_argument("--due")
    p_upd.add_argument("--clear-due", action="store_true")
    p_upd.add_argument("--project")
    p_upd.add_argument("--clear-project", action="store_true")
    p_upd.add_argument("--status", choices=["draft", "todo", "done"])
    p_upd.add_argument("--json", action="store_true")

    p_del = sub.add_parser("delete", help="Delete a task")
    p_del.add_argument("id", type=int)
    p_del.add_argument("--json", action="store_true")

    p_week = sub.add_parser("weekly", help="Collect weekly report data")
    p_week.add_argument("--preset", default="this-week", choices=["this-week", "last-week", "last-7"])
    p_week.add_argument("--start")
    p_week.add_argument("--end")
    p_week.add_argument("--include-incomplete", action="store_true")
    p_week.add_argument("--export-dir")
    p_week.add_argument("--json", action="store_true")

    p_set = sub.add_parser("settings", help="Read/write SQLite settings")
    p_set_sub = p_set.add_subparsers(dest="set_cmd", required=True)
    p_sg = p_set_sub.add_parser("get")
    p_sg.add_argument("key")
    p_sg.add_argument("--json", action="store_true")
    p_ss = p_set_sub.add_parser("set")
    p_ss.add_argument("key")
    p_ss.add_argument("value")
    p_ss.add_argument("--json", action="store_true")

    p_rem = sub.add_parser("remind", help="Run macOS reminder check & dialog")
    p_rem.add_argument("--slot", default="manual", choices=["1130", "1730", "manual", "auto"])
    p_rem.add_argument("--force", action="store_true")
    p_rem.add_argument("--message", default="")
    p_rem.add_argument("--no-ai", action="store_true")
    p_rem.add_argument("--json", action="store_true")

    p_aix = sub.add_parser("ai-extract", help="Use configured AI provider to extract structured tasks")
    p_aix.add_argument("--text", help="Text to extract; omit to read stdin")
    p_aix.add_argument("--status", default="draft", choices=["draft", "todo"])
    p_aix.add_argument("--json", action="store_true")

    p_aiw = sub.add_parser("ai-weekly", help="Use configured AI provider to polish weekly report")
    p_aiw.add_argument("--preset", default="this-week", choices=["this-week", "last-week", "last-7"])
    p_aiw.add_argument("--start")
    p_aiw.add_argument("--end")
    p_aiw.add_argument("--include-incomplete", action="store_true")
    p_aiw.add_argument("--json", action="store_true")

    p_cfg = sub.add_parser("config", help="Show or update ~/.today-left/config.json")
    p_cfg_sub = p_cfg.add_subparsers(dest="cfg_cmd", required=True)
    p_cfg_sub.add_parser("show")
    p_cfg_sub.add_parser("path")
    p_cfg_set = p_cfg_sub.add_parser("set")
    p_cfg_set.add_argument("key")
    p_cfg_set.add_argument("value")

    sub.add_parser("detect-agents", help="Auto-detect installed local agents and automation backends")

    p_sched = sub.add_parser("set-schedule", help="Update reminder times and launchd toggle")
    p_sched.add_argument("--times", nargs="+", required=True)
    p_sched.add_argument("--launchd", type=int, choices=[0, 1], default=1)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    store = TaskStore()
    config_mgr = ConfigManager(store.base_dir)
    ai_service = AIService(store, config_mgr)
    reminder_service = ReminderService(store, config_mgr, ai_service)

    try:
        if args.cmd == "board":
            data = store.today_board(args.today)
            if args.json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                _print_board_human(data)
            return 0

        if args.cmd == "projects":
            if args.proj_cmd == "list":
                res = store.list_projects(include_archived=args.include_archived)
            elif args.proj_cmd == "create":
                res = store.create_project(args.name, args.summary)
            elif args.proj_cmd == "update":
                archived = None if args.archived is None else bool(args.archived)
                res = store.update_project(args.id, name=args.name, summary=args.summary, archived=archived)
            else:
                res = {"deleted": store.delete_project(args.id)}
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "add":
            res = store.create_task(
                args.title,
                detail=args.detail,
                project_ref=args.project,
                priority=args.priority,
                due_date=args.due,
                status=args.status,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "import-json":
            raw = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
            payload = json.loads(raw)
            res = store.import_draft_payload(payload, status=args.status)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "confirm":
            res = store.confirm_drafts(args.ids, confirm_all=args.all)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "discard":
            res = store.discard_drafts(args.ids, discard_all=args.all)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "done":
            res = store.set_tasks_status(args.ids, "done")
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "reopen":
            res = store.set_tasks_status(args.ids, "todo")
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "update":
            res = store.update_task(
                args.id,
                title=args.title,
                detail=args.detail,
                priority=args.priority,
                due_date=args.due,
                clear_due=args.clear_due,
                project_ref=args.project,
                clear_project=args.clear_project,
                status=args.status,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "delete":
            res = {"deleted": store.delete_task(args.id)}
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "weekly":
            res = store.weekly_report_data(
                preset=args.preset,
                start=args.start,
                end=args.end,
                include_incomplete=args.include_incomplete,
            )
            if args.export_dir:
                out_dir = Path(args.export_dir).expanduser().resolve()
                out_dir.mkdir(parents=True, exist_ok=True)
                target = out_dir / res["suggested_filename"]
                target.write_text(res["plain_text"], encoding="utf-8", newline="\n")
                res["exported_path"] = str(target)
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(res["plain_text"])
                if "exported_path" in res:
                    print(f"已导出: {res['exported_path']}")
            return 0

        if args.cmd == "settings":
            if args.set_cmd == "get":
                res = {"key": args.key, "value": store.get_setting(args.key, "")}
            else:
                store.set_setting(args.key, args.value)
                res = {"key": args.key, "value": args.value}
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "remind":
            res = reminder_service.run_reminder(
                slot=args.slot,
                force=args.force,
                message=args.message,
                use_ai=not args.no_ai,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "ai-extract":
            raw_text = args.text if args.text is not None else sys.stdin.read()
            res = ai_service.extract_tasks(raw_text, status=args.status)
            notify_running_pet()
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "ai-weekly":
            res = ai_service.polish_weekly(
                preset=args.preset,
                start=args.start,
                end=args.end,
                include_incomplete=args.include_incomplete,
            )
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(res["text"])
            return 0

        if args.cmd == "detect-agents":
            print(json.dumps(detect_local_agents(config_mgr), ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "set-schedule":
            res = reminder_service.update_launchd_schedule(args.times, enabled=bool(args.launchd))
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "config":
            if args.cfg_cmd == "path":
                config_mgr.load()
                print(str(config_mgr.path))
            elif args.cfg_cmd == "show":
                print(json.dumps(config_mgr.masked_view(), ensure_ascii=False, indent=2))
            else:
                updated = config_mgr.save({args.key: args.value})
                print(json.dumps({"path": str(config_mgr.path), "updated": args.key, "config": updated}, ensure_ascii=False, indent=2))
            return 0

    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
