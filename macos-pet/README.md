# today-left macOS Companion & Cross-Agent Skill

[中文说明](README-ZH.md)

An optional, standalone **macOS native desktop pet + cross-agent Skill + passwordless local CLI** companion built on the core task workflow of `today-left` (`draft` confirmation, 5-group Today Board, project management, AI task extraction, and weekly reporting).

> **Connects to the main app by default:** Start and sign in to the main app first. The pet reads the current account list through `~/.today-left/bridge.json`. The menu can switch back to standalone mode and `~/.today-left/tasks.db`. The cross-agent Skill still uses the standalone store. `macos-pet/` uses Python's standard library plus native Swift/SwiftUI/AppKit (macOS 14+).

---

## Highlights

- **Cross-Agent Skill (`skill/SKILL.md`)**: Works across Antigravity, Codex, Claude Code, Cursor, and any `SKILL.md`-compatible agent, sharing one local SQLite database (`~/.today-left/tasks.db`). While the pet is connected to the main app, Skill writes stay in that standalone database.
- **Native macOS Desktop Pet (`TodayLeftPet.app`)**:
  - Tight, resizable transparent floating sheep (`56px–132px`, zero click-blocking outside the pet, draggable to all screen corners including top-right).
  - Click anywhere on the sheep to bloom a flip-aware **3-option orbital arc** (`Today` / `AI Capture` / `Weekly`).
  - Right-click opens a custom warm-cream care & settings card (pat, feed 3-stage cake, dance, nap, size presets, stroll toggle, AI settings).
  - Interactive physics: rub-to-pet cursor detection, drag velocity swing, landing squash-and-stretch, autonomous strolling/napping/stretching/snacking, drag-and-drop text/files onto the pet to create drafts.
  - Global hotkeys: `⌘⇧L` (toggle board) and `⌘⇧P` (show/hide pet).
- **Auto-Detected Local AI & Visual Automation Settings**:
  - Auto-scans installed local agents (`agy`, `codex`, `claude`) and OpenAI-compatible endpoints (OpenAI, DeepSeek, Qwen, Ollama).
  - Visual in-app UI to switch built-in AI engines, configure daily reminder times (default `11:30` & `17:30`), and switch between interactive macOS dialog vs banner notification.

---

## Layered Architecture

```text
macos-pet/
├── core/                         # Pure Python 3 stdlib domain & service layers
│   ├── models.py                 # Constants, SQLite schema, validation, report formatting
│   ├── store.py                  # TaskStore SQLite repository (projects/tasks/drafts/board/weekly)
│   ├── config.py                 # ConfigManager (~/.today-left/config.json) & local agent discovery
│   ├── ai_providers.py           # AIProvider strategy (Agy/OpenAI/Codex/Claude) + AIService
│   └── reminder.py               # macOS dialog/banner ReminderService & launchd schedule updater
├── cli/
│   └── today_left_cli.py         # Thin CLI adapter delegating to core/*
├── macos/
│   ├── Info.plist
│   ├── build_app.sh              # Compiles universal-style native TodayLeftPet.app bundle
│   └── Sources/
│       ├── Domain/Models.swift          # Codable DTOs & action/card enums
│       ├── Services/CLIBridge.swift     # CLIClientProtocol + PythonCLIClient
│       ├── State/PetViewModel.swift     # AppState reactive store & animation triggers
│       ├── State/PetBehaviorEngine.swift# Decoupled autonomous life/stroll state machine
│       ├── UI/Theme.swift               # Warm cream design tokens & SpriteLoader
│       ├── UI/PetCanvasView.swift       # Tight sprite renderer, 3-stage cake anim, rub-to-pet
│       ├── UI/OverlayViews.swift        # SpeechBubbleView, OrbitalArcView, PetContextCardView
│       ├── UI/BoardCardView.swift       # Today / AI Capture / Weekly / Projects / AI Settings
│       └── App/AppDelegate.swift        # Multi-window orchestration, hotkeys, menu bar
├── skill/
│   ├── SKILL.md                  # Standard cross-agent Skill specification
│   ├── install.sh                # One-command installer (Skill + App + launchd)
│   └── templates/                # Parameterized Antigravity scheduled automation templates
├── assets/                       # Transparent sheep PNG sprites
└── tests/
    └── test_core.py              # Offline unit & CLI integration tests
```

---

## Quick Start (macOS 14+)

```bash
bash macos-pet/skill/install.sh
```

This installs:
1. Cross-agent Skill to `~/.agents/skills/today-left/` (and symlinks into detected `~/.gemini/config/skills`, `~/.codex/skills`, `~/.claude/skills`).
2. `TodayLeftPet.app` to `~/Applications/TodayLeftPet.app`.
3. `launchd` agents for login autostart and scheduled `11:30` / `17:30` reminders (customizable inside the app's visual **AI & Automation Settings**).

## Running Tests

```bash
python3 -m unittest discover -s macos-pet/tests -v
```

## Rebuilding Only the macOS App

```bash
bash macos-pet/macos/build_app.sh
launchctl kickstart -k "gui/$(id -u)/com.todayleft.pet"
```

---

## Maintenance Rules

When maintaining or extending `macos-pet/`, follow these rules to keep the codebase clean and upstream-safe:

1. **Upstream Isolation**: Keep all macOS companion, passwordless CLI, and Skill changes strictly inside `macos-pet/`. Do not alter the encrypted vault or Windows packaging logic under `app/`, `tests/`, or `run.py`. Develop on feature branches and keep `master` aligned with upstream.
2. **One-Way Layered Dependencies**:
   - Python: `models.py` (pure logic, no I/O) ← `store.py` / `config.py` ← `ai_providers.py` ← `reminder.py` ← `cli/today_left_cli.py` (thin adapter only). Stay strictly on Python 3 stdlib (zero pip dependencies).
   - Swift: `Domain/` ← `Services/` (`CLIClientProtocol`) ← `State/` (`AppState`, `PetBehaviorEngine`) ← `UI/` ← `App/`. Stay strictly on Apple system frameworks (`Cocoa`, `SwiftUI`, `Carbon`).
3. **Zero Personal Paths, Secrets, or Build Artifacts**: Never commit `/Users/<username>`, API keys, `tasks.db`, `config.json`, or compiled `dist/*.app` bundles. Resolve all paths dynamically via `Path.home()`, `FileManager.default.homeDirectoryForCurrentUser`, or `Bundle.main`.
4. **Desktop Ergonomics & Energy Efficiency**:
   - Keep `PetWindow` tightly bounded to the pet sprite and render speech bubbles in a separate `ignoresMouseEvents = true` window so clicks around the pet are never blocked.
   - Keep animations frame-rate adaptive (12fps while idling/sleeping, 30fps during active motions, paused when hidden in the menu bar).
5. **Sync & Pre-Commit Verification Gate**:
   - After modifying `core/` or `cli/`, run `bash macos-pet/skill/install.sh` so the installed Skill scripts and `.app` bundle stay in sync.
   - Before every commit/PR, verify:
     - `python3 -m unittest discover -s macos-pet/tests -v`
     - `bash macos-pet/macos/build_app.sh`
     - `grep -rn "/Users/" macos-pet/ --exclude-dir=dist --exclude-dir=__pycache__` (must return no hardcoded personal paths)
