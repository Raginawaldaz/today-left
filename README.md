<div align="center">
  <img src="app/static/brand.png" width="128" alt="today-left" />
  <h1>today-left</h1>
  <p>What's left for today</p>
  <p><a href="README-ZH.md">中文</a></p>
</div>

A daily work list. Open the app, sign in or register, then see what is still left for today. You can add tasks by hand, or connect an LLM to turn a block of text or a screenshot into a project name, notes, and to-dos.

## Quick start

- Windows
- Python 3.11
- The virtual environment directory is fixed as `venv`

```powershell
cd D:\today-left
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Call Python from `venv` directly. You do not need to activate the environment first.

Double-click `run.bat`, or:

```powershell
.\venv\Scripts\python.exe run.py
```

After the desktop window opens, a sheep appears at the bottom-right. It asks you to sign in first. After login, click the sheep to see today's list, mark items done, or add a task. Closing the main window to the tray leaves the sheep on the desktop. The Settings page can turn the sheep off, change its size, pictures, and name.

To start only the local server without opening a window:

```powershell
.\venv\Scripts\python.exe run.py --no-window --port 8000
```

Then visit `http://127.0.0.1:8000`.

## Daily use

- The Today page groups items as overdue, due today, in progress, later, and completed today
- Unfinished items carry over to the next day
- The left side manages projects; deleting a project keeps its tasks as unassigned
- The Settings page can turn the desktop pet on or off, change its size, pictures, and name, and store an LLM endpoint. You can still use the app manually without configuring one
- When exporting a weekly report as `.txt`, the desktop window first asks you to choose a folder, then writes the file there
- You can bind a project to a local Git folder. Weekly reports then read commit metadata for the selected dates, without copying the repository or reading source diffs

Smart capture first shows a draft and writes to the list only after you confirm. You can paste text. If the model supports images, you can also paste a screenshot with Ctrl+V, or drag or choose a PNG / JPG / WebP image.

## Accounts and local data

Register on first use. After that, you must sign in every time you open the app. Login state is not remembered. You can check Remember me on the login page so the last username and password are filled in next time; you still need to click Sign in.

- Usernames and passwords stay on this machine
- The account table stores passwords only as irreversible hashes
- If you check Remember me, the username and password are saved with the current Windows user's local protection so the login page can fill them in
- Each account's projects, tasks, and LLM settings are encrypted separately
- If you forget the password, that account's data cannot be recovered
- Previously unencrypted `today-left.db` and `config.json` files are not imported automatically; a new account starts with an empty list

Local files:

- When running from source, accounts, encrypted lists, and logs are stored in `data/` inside the project
- The account table is in `data/accounts.json`
- Each account's encrypted data is in `data/vaults/`
- Remembered login credentials are in `data/remember_login.bin`
- Custom pet name and pictures are in `data/pet_custom/`

## Smart capture and LLM

On the Settings page, fill in:

- Endpoint URL
- API Key
- Model name
- Whether image input is supported

OpenAI-compatible endpoints work, for example:

- OpenAI: `https://api.openai.com/v1`
- Tongyi Qianwen: `https://dashscope.aliyuncs.com/compatible-mode/v1`
- Local Ollama: `http://localhost:11434/v1`

The API Key is encrypted on this machine for the currently signed-in account and is not shown on the page. After you change the endpoint URL, you need to enter the Key again. LLM settings are independent for each account.

When you use smart capture, the entered text, screenshots, and existing project names are sent to the configured provider. Enter sensitive content by hand, or use a local model. Local encryption only protects files on disk; it does not change this sending behavior.

## Packaging

```powershell
.\build.bat
```

The script installs development dependencies, runs tests, then uses PyInstaller to produce a single file:

`dist\today-left.exe`

You can copy this exe to the desktop and double-click it to run. The packaged data directory is found or created as follows:

- Look for a folder named `today-left` at the root of a local fixed disk, preferring a drive other than C; if D exists, check D first
- When that folder is found, use `data/` inside it
- If no such folder exists on any drive, create `today-left\data` on the preferred non-C drive; if only C is available, create `C:\today-left\data`
- The search only checks whether this folder already exists at each drive root; it does not scan other files on the disk
- If `D:\today-left` (or `today-left` at the root of another non-C drive) already exists, the exe continues to use `data/` inside it
- Repackaging or upgrading does not clear files already in `data/`

## Tests

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

## Desktop sheep

The Windows desktop app includes the sheep. After login it reads the current account's encrypted list and does not keep a plaintext task copy. The sheep breathes, reacts to task status, and may stroll, snack, or nap when idle. Right-click to pat, feed, dance, nap, or toggle autonomous strolling. Drag the sheep to the left or right screen edge and it turns sideways so only its head peeks in; hover or click to stand it back up, or drag it away from the edge to restore the full view. Position, visibility, enabled state, size, the stroll switch, and the peek side are stored in `data/pet.json`.

After login, the today card can save a note or hand a task to a local agent. The composer at the bottom accepts multiple lines: Enter saves a task, Shift+Enter inserts a line break, and Ctrl+Enter sends the text to the selected agent. When saving, the first line can carry marks: `!高` `!中` `!低` set the priority, `#今天` `#明天` `#无` or `#2026-12-31` set the due date, and `@项目名` files the task under a project (created automatically if missing). Without a date mark the task is still due today.

Drop text, a screenshot, or a `.txt` / `.md` file onto the sheep to open smart capture in the main window with the content prefilled; review it, then click start. Before login the sheep only asks you to sign in.

At 11:30 and 17:30, if anything is overdue, due today, or in progress, the sheep sums it up once in a speech bubble; when the sheep is hidden, a card appears at the bottom-right instead. The card scans this machine for Claude Code, Cursor Agent, Antigravity (`agy`), CodeBuddy, Pi, DeepSeek Harness (`dsh`), Kimi Code, MiniMax Code, Codex CLI, Grok Build, Muse Code, ZCode, GitHub Copilot CLI, Gemini CLI, Qoder, Qoder CN, and TRAE CLI, and the list only shows the ones that can be started. today-left starts the official CLI directly and does not read or store those tools' credentials. Sign in to each CLI in a terminal first. For CodeBuddy it prefers the standalone `codebuddy` CLI and, when that is not installed, falls back to the headless `codebuddy` kernel bundled with the WorkBuddy desktop app (the CLI still needs to be signed in once). If the task's project already has a local folder, that folder is used; otherwise the card asks you to pick one. You confirm the folder before the run. The agent runs as your Windows user and may edit files. It is not given a flag that skips permission checks, so a step that needs to run a command may be refused and shown in the result. Do not hand over a sensitive folder casually. Only one job runs at a time. After a task is handed to an agent, progress and the result appear under that task. Each result card can be collapsed with `-` and opened again with `+`. A prompt sent from the bottom composer still shows its status card above the input area. Cancel a running job from its status card. The last selected agent is stored in `data/pet.json`.

The Settings page can change the Windows pet size, move the pet back to the center of the screen, rename it, and upload transparent PNG or WebP pictures. The idle picture is required. Happy, urgent, and draft pictures are optional; missing ones use the idle picture. Uploads are trimmed of transparent edges and scaled to 360x360. The custom name and pictures are stored on this machine in `data/pet_custom/`, not per account, because the pet is shown before login. Restoring the default sheep puts the original look and lines back.

## License

This project is licensed under the [MIT License](LICENSE). Copyright belongs to Reynolds.
