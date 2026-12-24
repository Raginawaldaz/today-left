"""macOS native reminder dialog/banner dispatcher and launchd schedule updater."""

from __future__ import annotations

import os
import re
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .ai_providers import AIService
from .config import ConfigManager
from .store import TaskStore


def _applescript_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _run_osascript(script: str) -> str | None:
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if res.returncode != 0:
        return None
    return res.stdout.strip()


def notify_running_pet() -> None:
    res = subprocess.run(["pgrep", "-x", "TodayLeftPet"], capture_output=True, text=True)
    if res.returncode == 0:
        subprocess.run(["pkill", "-USR1", "-x", "TodayLeftPet"], capture_output=True, text=True)


def auto_slot(now: datetime) -> str:
    hm = now.hour * 60 + now.minute
    if 11 * 60 + 20 <= hm < 17 * 60 + 20:
        return "1130"
    if hm >= 17 * 60 + 20:
        return "1730"
    return "manual"


class ReminderService:
    """Coordinates scheduled/manual reminder notifications and launchd plist updates."""

    def __init__(
        self,
        store: TaskStore,
        config_manager: ConfigManager,
        ai_service: AIService | None = None,
    ) -> None:
        self.store = store
        self.config_manager = config_manager
        self.ai_service = ai_service or AIService(store, config_manager)

    def run_reminder(
        self,
        *,
        slot: str = "manual",
        force: bool = False,
        message: str = "",
        use_ai: bool = True,
    ) -> dict[str, Any]:
        if slot == "auto":
            slot = auto_slot(datetime.now())
        board = self.store.today_board()
        counts = board["counts"]
        today_str = board["today"]

        if not force and slot in {"1130", "1730"}:
            if self.store.get_setting(f"last_reminded_{slot}", "") == today_str:
                return {"reminded": False, "reason": "already_reminded_today", "counts": counts}
        snooze_until = self.store.get_setting("snooze_until", "")
        if not force and snooze_until:
            try:
                if datetime.now() < datetime.fromisoformat(snooze_until):
                    return {"reminded": False, "reason": "snoozed", "counts": counts}
            except ValueError:
                pass
        reminder_mode = self.store.get_setting("reminder_mode", "dialog")

        if counts["unconfirmed_total"] == 0:
            return {"reminded": False, "reason": "nothing_pending", "counts": counts}

        notify_running_pet()

        ai_advice = message.strip()
        if not ai_advice and use_ai:
            ai_advice = self.ai_service.generate_reminder_advice(board) or ""

        lines: list[str] = []
        if ai_advice:
            lines.append(f"🐑 懒羊羊 AI 建议：{ai_advice}")
            lines.append("")
        if counts["drafts"] > 0:
            lines.append(f"• 未确认草稿：{counts['drafts']} 条")
            for item in board["drafts"][:3]:
                lines.append(f"  - [草稿] {item['title']}")
        if counts["overdue"] > 0:
            lines.append(f"• 已逾期任务：{counts['overdue']} 条")
            for item in board["overdue"][:3]:
                lines.append(f"  - [逾期] {item['title']}")
        if counts["due_today"] > 0:
            lines.append(f"• 今天到期：{counts['due_today']} 条")
            for item in board["due_today"][:3]:
                lines.append(f"  - [今日] {item['title']}")
        if counts["in_progress"] > 0:
            lines.append(f"• 进行中待办：{counts['in_progress']} 条")

        body = "\n".join(lines[:12])
        title = "懒羊羊 AI 提醒：还有事项未确认"

        if reminder_mode == "banner":
            summary = ai_advice or f"草稿 {counts['drafts']} · 逾期 {counts['overdue']} · 待办 {counts['remaining']}"
            _run_osascript(
                f'display notification "{_applescript_escape(summary)}" with title "{_applescript_escape(title)}" sound name "Glass"'
            )
            if slot in {"1130", "1730"}:
                self.store.set_setting(f"last_reminded_{slot}", today_str)
            return {"reminded": True, "action": "banner_notification", "ai_advice": ai_advice, "counts": counts}

        buttons = (
            '{"稍后提醒", "全部确认草稿", "去查看看板"}'
            if counts["drafts"] > 0
            else '{"稍后提醒", "勾选完成一项", "打开看板"}'
        )
        default_btn = '"全部确认草稿"' if counts["drafts"] > 0 else '"打开看板"'
        script = (
            f'display dialog "{_applescript_escape(body)}" '
            f'with title "{_applescript_escape(title)}" '
            f'buttons {buttons} default button {default_btn} with icon note'
        )
        out = _run_osascript(script)

        if slot in {"1130", "1730"}:
            self.store.set_setting(f"last_reminded_{slot}", today_str)

        action = "dismissed"
        if out and "全部确认草稿" in out:
            self.store.confirm_drafts(confirm_all=True)
            action = "confirmed_drafts"
        elif out and "勾选完成一项" in out:
            candidates = board["overdue"] + board["due_today"] + board["in_progress"]
            if candidates:
                choices = [f"#{t['id']} {t['title']}" for t in candidates]
                quoted = ", ".join(f'"{_applescript_escape(c)}"' for c in choices)
                pick = _run_osascript(
                    f'choose from list {{{quoted}}} with title "选择已完成的任务" with prompt "勾选以下哪一项为已完成？" with multiple selections allowed'
                )
                if pick and pick != "false":
                    picked_ids = []
                    for part in pick.split(", "):
                        if part.startswith("#"):
                            num = part[1:].split(" ", 1)[0]
                            if num.isdigit():
                                picked_ids.append(int(num))
                    if picked_ids:
                        self.store.set_tasks_status(picked_ids, "done")
                        action = f"completed:{picked_ids}"
        elif out and ("打开看板" in out or "去查看看板" in out):
            for candidate in (Path("/Applications/TodayLeftPet.app"), Path.home() / "Applications" / "TodayLeftPet.app"):
                if candidate.exists():
                    subprocess.Popen(["open", str(candidate)])
                    break
            action = "opened_board"
        elif out and "稍后提醒" in out:
            self.store.set_setting(
                "snooze_until",
                (datetime.now() + timedelta(minutes=30)).replace(microsecond=0).isoformat(),
            )
            action = "snoozed_30m"

        notify_running_pet()
        return {"reminded": True, "action": action, "counts": self.store.today_board()["counts"]}

    def update_launchd_schedule(self, times: list[str], *, enabled: bool = True, script_path: Path | None = None) -> dict[str, Any]:
        parsed: list[tuple[int, int]] = []
        clean_times: list[str] = []
        for raw in times:
            m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(raw))
            if not m:
                continue
            hh, mm = int(m.group(1)), int(m.group(2))
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                parsed.append((hh, mm))
                clean_times.append(f"{hh:02d}:{mm:02d}")
        if not parsed:
            parsed = [(11, 30), (17, 30)]
            clean_times = ["11:30", "17:30"]

        self.config_manager.save(
            {"reminder_times": clean_times, "automation_backend": "launchd" if enabled else "antigravity"}
        )

        plist_path = Path.home() / "Library" / "LaunchAgents" / "com.todayleft.reminder.plist"
        intervals_xml = "\n".join(
            f"""        <dict>
            <key>Hour</key>
            <integer>{hh}</integer>
            <key>Minute</key>
            <integer>{mm}</integer>
        </dict>"""
            for hh, mm in parsed
        )
        cli_script = script_path or (Path.home() / ".agents" / "skills" / "today-left" / "scripts" / "today_left_cli.py")
        log_abs = str(self.config_manager.base_dir / "reminder.log")
        plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.todayleft.reminder</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/env</string>
        <string>python3</string>
        <string>{cli_script}</string>
        <string>remind</string>
        <string>--slot</string>
        <string>auto</string>
    </array>
    <key>StartCalendarInterval</key>
    <array>
{intervals_xml}
    </array>
    <key>StandardOutPath</key>
    <string>{log_abs}</string>
    <key>StandardErrorPath</key>
    <string>{log_abs}</string>
</dict>
</plist>
"""
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        plist_path.write_text(plist_content, encoding="utf-8")
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/com.todayleft.reminder"], capture_output=True)
        if enabled:
            time.sleep(0.5)
            subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)], capture_output=True)
        return {"times": clean_times, "launchd_enabled": enabled}
