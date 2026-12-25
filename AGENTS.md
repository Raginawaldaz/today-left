# AGENTS.md

This guide defines architecture boundaries, coding conventions, and verification commands for AI agents working in `today-left`.

---

## Repository Layout & Boundaries

1. **Core desktop / FastAPI Encrypted App (`app/`, `tests/`, `run.py`)**
   - Local FastAPI + in-memory SQLite + AES-GCM encrypted vault + PyWebView desktop wrapper.
   - Never break encryption invariants, `LocalGuardMiddleware`, or Windows path discovery (`app/core/paths.py`).
   - Windows shows a sheep overlay from `app/pet/window.py` and `app/pet/desktop.py`. Pet data goes through `app/pet/service.py` into `app/core/db.py`. Do not write a plaintext task copy for the pet.
   - Dragging text or files onto the sheep goes through `app/pet/drop.py` and opens smart capture in the main window. The today card parses `!高` `#明天` `@项目` marks via `app/pet/quick_syntax.py`.
   - Due reminders live in `app/due/`. The 11:30 / 17:30 summary is `app/due/summary.py`; the last sent slot is stored per account in the encrypted vault.
   - Run tests with: `pytest -q` (inside the project venv).

---

## Development Rules

1. **No hardcoded personal paths or secrets**: Never commit `/Users/<name>`, API keys, `tasks.db`, `config.json`, or compiled `dist/` bundles.
2. **Preserve transparent click-through ergonomics**: On Windows, keep the speech bubble click-through and keep the sheep window tight to the sprite.
3. **Always run verification before committing**:
   - Python tests: `pytest -q` for `tests/`
   - Check for stray hardcoded user paths: `grep -rn "/Users/" app/ tests/`
