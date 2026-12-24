---
name: today-left
description: Local personal task board, smart text/screenshot extraction, weekly report generator, and macOS desktop pet companion. Use when the user asks to log tasks from text/chat/screenshots, check what's left today ("今天还剩什么"), confirm drafts, mark tasks done, manage projects, trigger reminders, or generate a weekly report.
---

# today-left (Cross-Agent Skill & macOS Companion)

A passwordless, local-first daily task workflow distilled from `today-left`.
All data lives in `~/.today-left/tasks.db` (SQLite) and `~/.today-left/config.json`, syncing automatically with the macOS **TodayLeftPet** floating desktop pet and scheduled reminders.

## CLI Location

```bash
CLI="python3 ~/.agents/skills/today-left/scripts/today_left_cli.py"
```

After any write command (`add`, `import-json`, `confirm`, `discard`, `done`, `reopen`, `update`, `delete`), optionally signal the running desktop pet for instant refresh:

```bash
pkill -USR1 -x TodayLeftPet 2>/dev/null || true
```

---

## Core Workflows

### 1. Smart Extract (Text / Chat / Screenshots -> Draft -> Confirm)

When the user pastes text, chat logs, meeting notes, or screenshots and asks to extract/record tasks:

1. Fetch existing projects and today's date:
   ```bash
   date +%Y-%m-%d
   python3 ~/.agents/skills/today-left/scripts/today_left_cli.py projects list --include-archived --json
   ```
2. Parse the input directly using the active Agent's own reasoning/vision and produce JSON:
   ```json
   {
     "projects": [
       {
         "name": "项目名称",
         "summary": "简短项目背景（可选）",
         "existing_id": null,
         "tasks": [
           {
             "title": "待办标题",
             "detail": "补充细节（可选）",
             "priority": "medium",
             "due_date": "YYYY-MM-DD"
           }
         ]
       }
     ]
   }
   ```
   Rules:
   - `priority` must be `high`, `medium`, or `low`.
   - `due_date` must be `YYYY-MM-DD` or `null` (resolve relative dates against today; never guess if omitted).
   - Match existing project names exactly and fill `existing_id` when applicable.
3. Import as `draft` (unless the user asks to skip confirmation):
   ```bash
   python3 ~/.agents/skills/today-left/scripts/today_left_cli.py import-json --status draft --json <<'EOF'
   { ... }
   EOF
   pkill -USR1 -x TodayLeftPet 2>/dev/null || true
   ```
4. Present the draft with task IDs so the user can confirm (`confirm --all` / `confirm <id...>`) or discard (`discard <id...>`). Unconfirmed drafts stay in `draft` and will trigger scheduled reminders until confirmed.

### 2. Today Board & Task Updates

```bash
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py board --json
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py add --title "..." --priority medium --due YYYY-MM-DD --status todo --json
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py confirm --all --json
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py done 1 2 --json
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py reopen 1 --json
```

### 3. Weekly Report

```bash
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py weekly --preset this-week --include-incomplete --json
```

Use `plain_text` for raw records, or summarize strictly from `done_tasks` (and optional `incomplete_tasks`) without inventing facts. Pass `--export-dir <path>` to save a `.txt` report.

### 4. Auto-Detect Local Agents & Reminders

```bash
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py detect-agents
python3 ~/.agents/skills/today-left/scripts/today_left_cli.py remind --force --json
```
