<div align="center">
  <img src="app/static/brand.png" width="128" alt="today-left" />
  <h1>today-left</h1>
  <p>What's left for today</p>
  <p><a href="README-ZH.md">Chinese</a></p>
</div>

## What it is

today-left is a daily to-do list that lives only on your computer. Sign in, and you see at a glance what is still left for today.

- Add tasks by hand, or hand a block of text or a screenshot to an LLM, which turns it into a project, notes, and to-dos. Nothing is saved until you confirm.
- The Windows desktop app has a main window, a system tray icon, and a desktop sheep. The sheep shows your list, takes quick notes, reminds you when things are due, and can hand a task to a coding agent already installed on your machine.
- Accounts and lists are encrypted on disk. There is no cloud sync.

The interface is in Chinese. This README uses English names for those labels.

## Quick start

Requirements:

- Windows
- Python 3.11
- The virtual environment directory is fixed as `venv`

From the project root:

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Call the Python inside `venv` directly; you do not need to activate it. To run tests or build the exe, install the development requirements instead:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Start the app in one of two ways:

- Double-click `run.bat`. If `venv` does not exist yet, it creates it and installs `requirements.txt` first
- Or run `.\venv\Scripts\python.exe run.py`

Add `--debug` for verbose logs when troubleshooting.

Register an account the first time. Once the desktop window opens, the sheep appears at the bottom-right.

## Daily use

### Today

The Today page groups tasks like this:

| Group | Meaning |
| --- | --- |
| Overdue | Due before today and not done |
| Due today | Due today |
| In progress | Unfinished tasks with no due date |
| Later | Due after today; collapsed by default |
| Completed today | Tasks you finished today |

Unfinished tasks carry over to the next day on their own; you do not need to move them.

Type a task in the box at the top and press Enter to add it. You can pick a due date and due time first. For longer details, use the detailed-create button. After deleting a task, an undo option appears.

### Projects

The sidebar lets you create, edit, archive, and unarchive projects. Archived projects are kept in their own section. Deleting a project keeps its tasks; they become unassigned.

When at least one task is not in a project, the sidebar shows a no-project entry for those tasks, including ones finished on earlier days. You can open, reopen, or delete them there. The entry is hidden when there are no unassigned tasks.

A project (and the "no project" group on the weekly page) can be linked to a local folder. The weekly report then lists the files created or changed on the selected days; if the folder is a Git repository, it reads the commits instead. The folder is also the default working directory when you hand a task to an agent.

Tasks can have linked files: when an agent runs a task, files it creates or changes in the working directory are recorded on the task automatically, and you can add or remove files by hand in the task editor (removing only deletes the record, never the file).

### Weekly report

Pick this week, last week, the last 7 days, or a custom range. The page lists, day by day, the tasks you finished and the commits in linked repositories. Tick what to include.

- Files are sent to the AI by name and date only. Tick "read content" on a single file (modern Word, Excel, PowerPoint, txt, md, csv) to include a text excerpt; PDF and legacy Office formats are name-only
- Only commit metadata is read (message, time, author). The repository is not copied, source diffs are not read, and merge commits are skipped
- Only your own commits are shown by default. Fill in your Git name and email on the Settings page; if you leave them empty, the repository's own Git config is used
- You can add your unfinished tasks as reference
- You can write your own requirements for the report; they are saved per account
- With an LLM configured (or a local agent chosen in Settings), click generate with AI. You can edit the result
- Export as `.txt` first asks the desktop window for a folder to save into

## Smart capture and LLM

The LLM is optional. The app is fully usable by hand without one.

On the Settings page, fill in:

- Endpoint URL
- API Key
- Model name
- Whether the model accepts image input

OpenAI-compatible endpoints work, for example:

- OpenAI: `https://api.openai.com/v1`
- Tongyi Qianwen: `https://dashscope.aliyuncs.com/compatible-mode/v1`
- Local Ollama: `http://localhost:11434/v1`

Once configured, click smart capture at the top of the Today page:

1. Paste text. If the model accepts images, you can also paste a screenshot with Ctrl+V, or drag or choose a PNG / JPG / WebP image
2. Click start. You get a draft with a project name, project notes, and to-dos
3. Review and edit it. You can merge into an existing project. Nothing is written to your list until you confirm

The API Key is encrypted for the current account and is never shown on the page again. After you change the endpoint URL, enter the Key again. LLM settings are independent for each account.

Smart capture and the AI weekly report send what you entered (text, screenshots, existing project names, and the selected tasks and commits for a report) to the provider you configured. Local encryption only protects files on disk; it does not change that. Enter sensitive content by hand, or use a local model.

### No key? Use a local agent

On the Settings page, choose local agent as the generation method instead of entering an endpoint and API Key. Pick an agent, a model, and a thinking level. Smart capture and the AI weekly report are then handled by that agent, and the result still lands in the same draft box or report box. Nothing is saved until you confirm. Switching methods does not erase a saved Key, and the choice is saved per account.

The supported agents are the same as for handing tasks to a local agent. Any that is installed can be chosen; the rest are greyed out in the list.

- How it runs: each call happens in an empty temporary folder. The material is written to `input.md` and screenshots to image files; the agent reads them and prints the result. The whole folder is deleted as soon as the run ends. A run stops after 5 minutes and can be cancelled while it works
- No per-agent restrictions: agents run with their usual permissions, the same as when you use them in a terminal, so they may read or write files and run commands. We can only warn you, not limit them. Hand over only content you trust, and enter sensitive content by hand
- Your text and screenshots go to the model service behind that agent
- Deleting temp files does not reach the agent's own session history: the agent may keep a plaintext copy on this computer, outside the encrypted vault
- Whether the agent can understand a screenshot is up to the agent itself. If it cannot, you get an error and your text and screenshots are kept so you can retry
- If the chosen agent is uninstalled or signed out, you get the reason. The app never silently falls back to an API Key

## Accounts and local data

- Register on first use. A username is 1 to 32 characters; a password is 8 to 128 characters
- You must sign in every time the app starts. Login state is not kept
- You can open several windows at once. Different accounts can sign in in different windows. If the same account is already open elsewhere, a second sign-in says that the account is already open in another window
- On the login page you can check Remember me: the username and password are filled in next time, and you still click Sign in. The credentials are saved with the current Windows user's local protection
- The account table stores passwords only as irreversible hashes
- Each account's projects, tasks, and LLM settings are encrypted separately
- If you forget the password, that account's data cannot be recovered
- Old unencrypted `today-left.db` and `config.json` files are not imported; a new account starts with an empty list

The `data/` directory contains:

| Path | Contents |
| --- | --- |
| `accounts.json` | Account table |
| `vaults/` | Each account's encrypted data |
| `remember_login.bin` | Remembered login credentials |
| `pet.json` | Sheep position, visibility, size, stroll switch, peek side, and last selected agent; no task content |
| `pet_custom/` | Custom sheep name and pictures |
| `today-left.log` | Runtime log |

When running from source, `data/` is inside the project root. Set the `TODAY_LEFT_DATA` environment variable to use another directory. For the packaged app, see "Packaging" below.

## Desktop sheep

The sheep appears only in the Windows desktop app. It reads the current account's encrypted list and does not keep a plaintext copy of your tasks. Before you sign in it only asks you to sign in.

### Today card

Click the sheep to open the Today card. It shows the same five groups as the main window, and you can mark items done right there. The composer at the bottom is for quick notes:

- Enter saves a task; Shift+Enter inserts a line break
- The first line can carry marks for priority (high / medium / low), due date (today / tomorrow / none / a date such as `#2026-12-31`), and `@ProjectName` to file the task under a project, which is created if missing. The exact tokens are listed in README-ZH.md
- Without a date mark, the task is due today; the none-date mark means no due date

### Dropping content

Drop text, a screenshot, or a `.txt` / `.md` file onto the sheep. The main window opens smart capture with the content prefilled; review it, then click start.

### Behavior and appearance

The sheep breathes, reacts to your task status, and may stroll or nap when idle. Right-click to pat, feed, dance, nap, toggle autonomous strolling, or open the main window. Drag it to the left or right screen edge and it turns sideways so only its head peeks in; hover or click to stand it back up, or drag it away from the edge to restore the full view.

The Settings page lets you:

- Turn the desktop pet on or off
- Change its size
- Move it back to the center of the screen
- Rename it and upload transparent PNG or WebP pictures

The idle picture is required. The happy and urgent pictures are optional; missing ones use the idle picture. Uploads are trimmed of transparent edges and scaled to 360x360. The custom name and pictures are stored per machine, not per account, because the sheep is shown before login. The pictures are plain files in `data/pet_custom/`. Restore default sheep brings back the original look and lines.

Closing the main window sends it to the tray, and the sheep stays on the desktop.

## Reminders

There are two kinds.

**Before a task is due:** for an unfinished task with a due date, you get a reminder one hour and again half an hour before it is due. A task without a due time counts as due at 23:59 that day. Tasks that are already overdue are not reminded again.

**Daily summary:** at 11:30 and 17:30, if anything is overdue, due today, or in progress, you get one summary. If there is nothing, you are not interrupted.

When the sheep is visible, both kinds appear in its speech bubble. When it is hidden or turned off, a card appears at the bottom-right instead.

## Handing tasks to a local agent

The sheep can hand a task to a coding agent already on your computer. This is separate from reminders and does not need an LLM configured.

Supported agents: Claude Code, Cursor Agent, Antigravity (`agy`), WorkBuddy, Pi, DeepSeek Harness (`dsh`), Kimi Code, MiniMax Code, Codex CLI, Grok Build, Muse Code, ZCode, GitHub Copilot, Gemini CLI, Qoder, Qoder CN, TRAE CLI, and opencode.

How it works:

1. Install the official CLI and sign in to it in a terminal first; for WorkBuddy, the first hand-off opens a browser sign-in page automatically, so you do not need to find a terminal. today-left only launches these CLIs; it does not read or store their credentials
2. Open the Today card and choose an agent. The list only shows the ones that can be started on this machine
3. Click the hand-off button on a task, or press Ctrl+Enter in the bottom composer to send its text straight to the agent
4. Working folder: if the task's project is linked to a local folder, that folder is used; otherwise you are asked to pick one. You confirm the folder and the prompt before it starts
5. Progress and results appear in the Today card. A result can be copied, collapsed with `-`, and opened again with `+`. A running job can be cancelled. After a hand-off to Claude Code or WorkBuddy, that session shows up in the agent's own list, and the card can open it in the agent

Keep in mind:

- The agent runs as your Windows user in that folder and may edit files and run commands. Do not hand over a sensitive folder casually
- No flag that skips permission checks is passed, so a step that needs to run a command may be refused; this is shown in the result
- Only one job runs at a time, and a job is limited to 15 minutes
- WorkBuddy prefers the standalone `codebuddy` CLI. If it is not installed, the headless kernel bundled with the WorkBuddy desktop app is used. When it is not signed in or the session expires, the first hand-off starts a temporary local sign-in service and opens the login page in your default browser; the original task continues automatically after sign-in, with no need to run `/login` or use a terminal
- For Claude Code, Cursor Agent, Antigravity, WorkBuddy, Pi, GitHub Copilot, and opencode, the confirmation step also lets you choose the model and, where supported, thinking effort and mode (Agent / Plan / Ask)

## Packaging

```powershell
.\build.bat
```

The script installs development dependencies, runs the tests, then uses PyInstaller to produce a single file, `dist\today-left.exe`. Copy it to the desktop and double-click to run.

The packaged app finds its data directory like this:

- It looks for a folder named `today-left` at the root of each local fixed disk, preferring a drive other than C, and checking D first if it exists. When found, it uses `data/` inside it
- If no such folder exists on any drive, it creates `today-left\data` on the preferred non-C drive; if only C is available, it creates `C:\today-left\data`
- It only checks whether that folder exists at each drive root; it does not scan other files on the disk
- Repackaging or upgrading does not clear files already in `data/`

## Tests

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

To start only the local server without a desktop window while troubleshooting:

```powershell
.\venv\Scripts\python.exe run.py --no-window --port 8000
```

Then visit `http://127.0.0.1:8000`. Without `--port`, a free port is chosen automatically. This mode has no tray icon, sheep, or folder picker, and it is not the daily way to run the app.

## License

This project is licensed under the [MIT License](LICENSE). Copyright belongs to Reynolds.
