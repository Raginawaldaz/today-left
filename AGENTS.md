# AGENTS.md

This guide defines architecture boundaries, coding conventions, and verification commands for AI agents working in `today-left`.

---

## Repository Layout & Boundaries

This repository has two subsystems. Keep unrelated refactors scoped, but the desktop pet now reads the encrypted main app after login:

1. **Core desktop / FastAPI Encrypted App (`app/`, `tests/`, `run.py`)**
   - Local FastAPI + in-memory SQLite + AES-GCM encrypted vault + PyWebView desktop wrapper.
   - Never break encryption invariants, `LocalGuardMiddleware`, or Windows path discovery (`app/core/paths.py`).
   - Windows shows a sheep overlay from `app/pet/window.py` and `app/pet/desktop.py`. Pet data goes through `app/pet/service.py` into `app/core/db.py`. Do not write a plaintext task copy for the pet.
   - Run tests with: `pytest -q` (inside the project venv).

2. **macOS Desktop Pet & Cross-Agent Skill (`macos-pet/`)**
   - Default mode connects TodayLeftPet to the running main app through `~/.today-left/bridge.json` and `/api/pet/*`. The pet token can open only those pet routes.
   - Standalone Skill / CLI mode still shares `~/.today-left/tasks.db` and `~/.today-left/config.json`. Do not auto-fallback between the two stores.
   - Zero external Python dependencies (Python 3.10+ stdlib only) and zero external Swift packages (Cocoa / SwiftUI / Carbon only).

---

## `macos-pet/` Layered Architecture

Maintain strict one-way dependencies across layers:

### Python Layers (`macos-pet/core/` & `macos-pet/cli/`)
- `core/models.py`: Domain constants, SQLite schema, input validators, date & plain-report formatters. **No I/O or subprocess calls.**
- `core/store.py`: `TaskStore` SQLite repository (projects, tasks, drafts, `today_board`, `weekly_report_data`, SQLite settings). Accept `base_dir: Path` via DI for isolated testing.
- `core/config.py`: `ConfigManager` (`config.json`) and `detect_local_agents()` discovery. Never return raw API keys in display outputs (`masked_view()`).
- `core/ai_providers.py`: `AIProvider` ABC (`AgyCLIProvider`, `OpenAICompatProvider`, `CodexCLIProvider`, `ClaudeCLIProvider`) + `AIService`. Always accept an optional injected `AIProvider` for offline unit testing.
- `core/reminder.py`: `ReminderService` (macOS AppleScript dialog/banner, daily slot deduplication, `launchd` plist generation, `SIGUSR1` pet refresh).
- `cli/today_left_cli.py`: Thin CLI argument parser and JSON output formatter only. Do not place business logic here.

### Swift Layers (`macos-pet/macos/Sources/`)
- `Domain/Models.swift`: Pure `Codable` DTOs and state enums (`SheepAction`, `PetCardMode`).
- `Services/CLIBridge.swift`: `CLIClientProtocol` and `PythonCLIClient`. Never hardcode absolute user home directories (always resolve via `FileManager.default.homeDirectoryForCurrentUser` or `Bundle.main`).
- `Services/MainAppClient.swift`: Connects to the main app pet API using `~/.today-left/bridge.json`. `SwitchableCLIClient` selects main-app or standalone CLI; default is main app.
- `State/PetViewModel.swift`: `AppState` (`ObservableObject`), single source of truth for board data, AI calls, pet size, and reactive animations.
- `State/PetBehaviorEngine.swift`: Autonomous pet behavior & stroll scheduler, decoupled from window setup.
- `UI/Theme.swift`: `CreamTheme` palette & `SpriteLoader` (loads sprites from `Bundle.main`).
- `UI/PetCanvasView.swift`: Tight pet sprite renderer (zero invisible hit-blocking padding) + `PetInteractiveHostingView` (drag, rub-to-pet, file/text drop).
- `UI/OverlayViews.swift`: Separate windows for click-through `SpeechBubbleView`, flip-aware `OrbitalArcView`, and custom right-click `PetContextCardView`.
- `UI/BoardCardView.swift`: Compact cards (`today`, `aiCapture`, `weekly`, `projects`, `settings`).
- `App/AppDelegate.swift`: Multi-window orchestration (`PetWindow`, `ClickThroughWindow`, `BoardPanel`), global hotkeys (`⌘⇧L`, `⌘⇧P`), screen clamping, and menu bar.

---

## Development Rules

1. **No hardcoded personal paths or secrets**: Never commit `/Users/<name>`, API keys, `tasks.db`, `config.json`, `bridge.json`, or compiled `dist/*.app` bundles.
2. **Preserve transparent click-through ergonomics**: Keep `PetWindow` tightly bounded to the pet sprite and keep status bubbles in a separate `ignoresMouseEvents = true` window so clicks above/beside the pet are never blocked. On Windows, keep the speech bubble click-through and keep the sheep window tight to the sprite.
3. **Sync Skill scripts after CLI/core edits**: Whenever modifying `macos-pet/core/*` or `macos-pet/cli/today_left_cli.py`, run `bash macos-pet/skill/install.sh` (or sync `core/` + `today_left_cli.py` into `~/.agents/skills/today-left/scripts/`) before restarting `TodayLeftPet.app`.
4. **Always run verification before committing**:
   - Python tests: `pytest -q` for `tests/`, and `python3 -m unittest discover -s macos-pet/tests -v` for the Skill store
   - Swift build (on macOS): `bash macos-pet/macos/build_app.sh`
   - Check for stray hardcoded user paths: `grep -rn "/Users/" macos-pet/ --exclude-dir=dist`
