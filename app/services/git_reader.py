"""只读查询本地 Git 仓库的提交元数据，不读取源码 diff。"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger

GIT_TIMEOUT_SECONDS = 10
GIT_DATE_BUFFER_DAYS = 1
GIT_FILE_LIMIT = 15
GIT_BODY_MAX = 200
GIT_SHORT_HASH_LEN = 7
GIT_HASH_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
RECORD_SEP = "\x1e"
FIELD_SEP = "\x1f"
ALLOWED_COMMANDS = frozenset({"rev-parse", "config", "log"})
LOG_FORMAT = (
    f"{RECORD_SEP}%H%n%aI%n%an%n%ae%n%s%n%b{FIELD_SEP}"
)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MSG_GIT_MISSING = "本机未安装 Git，无法读取提交记录"
MSG_PATH_MISSING = "仓库路径不存在或已移动"
MSG_NOT_REPO = "所选目录不是有效的 Git 仓库"
MSG_TIMEOUT = "读取 Git 仓库超时"
MSG_QUERY_FAILED = "无法读取该 Git 仓库"
MSG_NO_AUTHOR = "未配置 Git 作者信息，无法筛选本人提交。可在设置中填写，或关闭「仅看我的提交」"


def _log_git_event(event: str) -> None:
    get_logger().error("%s", event)


def _subprocess_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "shell": False,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": GIT_TIMEOUT_SECONDS,
        "check": False,
    }
    if sys.platform == "win32" and CREATE_NO_WINDOW:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    return kwargs


def _command_allowed(args: list[str]) -> bool:
    if not args or args[0] not in ALLOWED_COMMANDS:
        return False
    command = args[0]
    if command == "config":
        return len(args) == 3 and args[1] == "--get" and args[2] in {
            "user.name",
            "user.email",
        }
    if command == "rev-parse":
        return args[1:] in (
            ["--is-inside-work-tree"],
            ["--show-toplevel"],
        )
    return command == "log"


def _run_git(repo: Path, args: list[str]) -> dict[str, Any]:
    if not _command_allowed(args):
        _log_git_event("git_query_rejected")
        return {"ok": False, "code": "rejected", "stdout": "", "message": MSG_QUERY_FAILED}
    command = ["git", "-C", str(repo), *args]
    try:
        completed = subprocess.run(command, **_subprocess_kwargs())
    except FileNotFoundError:
        return {
            "ok": False,
            "code": "git_missing",
            "stdout": "",
            "message": MSG_GIT_MISSING,
        }
    except subprocess.TimeoutExpired:
        _log_git_event("git_query_timeout")
        return {"ok": False, "code": "timeout", "stdout": "", "message": MSG_TIMEOUT}
    except OSError:
        _log_git_event("git_query_failed")
        return {
            "ok": False,
            "code": "os_error",
            "stdout": "",
            "message": MSG_QUERY_FAILED,
        }
    if completed.returncode != 0:
        return {
            "ok": False,
            "code": "git_error",
            "stdout": completed.stdout or "",
            "message": MSG_QUERY_FAILED,
        }
    return {
        "ok": True,
        "code": "ok",
        "stdout": completed.stdout or "",
        "message": "",
    }


def _resolved_dir(path: str) -> Path | None:
    text = str(path or "").strip()
    if not text or "\x00" in text:
        return None
    try:
        resolved = Path(text).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    if not resolved.exists() or not resolved.is_dir():
        return None
    return resolved


def validate_git_repo(path: str) -> dict[str, Any]:
    """确认目录存在且为 Git 工作区，返回规范化路径。"""
    resolved = _resolved_dir(path)
    if resolved is None:
        missing = not str(path or "").strip()
        return {
            "ok": False,
            "path": "",
            "root": "",
            "message": "请填写仓库路径" if missing else MSG_PATH_MISSING,
        }
    inside = _run_git(resolved, ["rev-parse", "--is-inside-work-tree"])
    if not inside["ok"]:
        message = inside["message"]
        if inside["code"] == "git_error":
            message = MSG_NOT_REPO
        return {"ok": False, "path": "", "root": "", "message": message}
    if inside["stdout"].strip().lower() != "true":
        return {"ok": False, "path": "", "root": "", "message": MSG_NOT_REPO}
    toplevel = _run_git(resolved, ["rev-parse", "--show-toplevel"])
    root = resolved
    if toplevel["ok"] and toplevel["stdout"].strip():
        try:
            root = Path(toplevel["stdout"].strip()).resolve()
        except (OSError, RuntimeError):
            root = resolved
    return {
        "ok": True,
        "path": str(resolved),
        "root": str(root),
        "message": "",
    }


def parse_author_tokens(text: str) -> set[str]:
    parts = re.split(r"[,，\n]+", str(text or ""))
    return {item.strip().casefold() for item in parts if item.strip()}


def _read_repo_author(repo: Path) -> tuple[set[str], set[str]]:
    names: set[str] = set()
    emails: set[str] = set()
    name_result = _run_git(repo, ["config", "--get", "user.name"])
    email_result = _run_git(repo, ["config", "--get", "user.email"])
    if name_result["ok"] and name_result["stdout"].strip():
        names.add(name_result["stdout"].strip().casefold())
    if email_result["ok"] and email_result["stdout"].strip():
        emails.add(email_result["stdout"].strip().casefold())
    return names, emails


def resolve_author_filters(
    repo: Path,
    author_names: str,
    author_emails: str,
) -> tuple[set[str], set[str], bool]:
    names = parse_author_tokens(author_names)
    emails = parse_author_tokens(author_emails)
    if names or emails:
        return names, emails, True
    fallback_names, fallback_emails = _read_repo_author(repo)
    has_identity = bool(fallback_names or fallback_emails)
    return fallback_names, fallback_emails, has_identity


def commit_matches_author(
    author_name: str,
    author_email: str,
    names: set[str],
    emails: set[str],
) -> bool:
    name = str(author_name or "").strip().casefold()
    email = str(author_email or "").strip().casefold()
    if names and name in names:
        return True
    if emails and email in emails:
        return True
    return False


def is_git_hash(value: str) -> bool:
    return bool(GIT_HASH_RE.fullmatch(str(value or "").strip()))


def _local_date_text(author_iso: str) -> str:
    text = str(author_iso or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:10] if len(text) >= 10 else ""
    if parsed.tzinfo is None:
        return parsed.date().isoformat()
    return parsed.astimezone().date().isoformat()


def _clip_body(body: str) -> str:
    text = str(body or "").strip()
    if len(text) <= GIT_BODY_MAX:
        return text
    return text[:GIT_BODY_MAX].rstrip() + "…"


def _parse_numstat_line(line: str) -> dict[str, Any] | None:
    raw = line.rstrip("\n")
    if not raw.strip():
        return None
    parts = raw.split("\t")
    if len(parts) < 3:
        return None
    added_text, deleted_text, path = parts[0], parts[1], "\t".join(parts[2:])
    added = None if added_text == "-" else _safe_int(added_text)
    deleted = None if deleted_text == "-" else _safe_int(deleted_text)
    return {"path": path, "added": added, "deleted": deleted}


def _safe_int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def _files_summary(files: list[dict[str, Any]], file_count: int, truncated: bool) -> str:
    labels: list[str] = []
    for item in files:
        added = item.get("added")
        deleted = item.get("deleted")
        stat = ""
        if added is not None or deleted is not None:
            stat = f" (+{added or 0}/-{deleted or 0})"
        labels.append(f"{item.get('path') or ''}{stat}".strip())
    summary = "、".join(label for label in labels if label)
    if truncated:
        extra = f"...等共 {file_count} 个文件"
        summary = f"{summary}；{extra}" if summary else extra
    return summary


def parse_git_log(stdout: str) -> list[dict[str, Any]]:
    commits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for chunk in str(stdout or "").split(RECORD_SEP):
        if not chunk.strip():
            continue
        header, separator, rest = chunk.partition(FIELD_SEP)
        if not separator:
            continue
        lines = header.split("\n")
        if len(lines) < 5:
            continue
        commit_hash = lines[0].strip()
        if not commit_hash or commit_hash in seen:
            continue
        seen.add(commit_hash)
        files: list[dict[str, Any]] = []
        for line in rest.splitlines():
            parsed = _parse_numstat_line(line)
            if parsed is not None:
                files.append(parsed)
        file_count = len(files)
        truncated = file_count > GIT_FILE_LIMIT
        kept = files[:GIT_FILE_LIMIT]
        commits.append(
            {
                "hash": commit_hash,
                "short_hash": commit_hash[:GIT_SHORT_HASH_LEN],
                "author_iso": lines[1].strip(),
                "author_name": lines[2].strip(),
                "author_email": lines[3].strip(),
                "date": _local_date_text(lines[1]),
                "subject": lines[4].strip(),
                "body": _clip_body("\n".join(lines[5:])),
                "files": kept,
                "file_count": file_count,
                "files_truncated": truncated,
                "files_summary": _files_summary(kept, file_count, truncated),
            }
        )
    return commits


def _public_commit(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "hash": item["hash"],
        "short_hash": item["short_hash"],
        "date": item["date"],
        "subject": item["subject"],
        "body": item["body"],
        "files": item["files"],
        "file_count": item["file_count"],
        "files_truncated": item["files_truncated"],
        "files_summary": item["files_summary"],
    }


def _normalize_dates(dates: list[str]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for item in dates:
        text = str(item or "").strip()[:10]
        if len(text) != 10 or text in seen:
            continue
        try:
            date.fromisoformat(text)
        except ValueError:
            continue
        seen.add(text)
        unique.append(text)
    return unique


def _since_until(dates: list[str]) -> tuple[str, str] | None:
    days = _normalize_dates(dates)
    if not days:
        return None
    start = date.fromisoformat(min(days)) - timedelta(days=GIT_DATE_BUFFER_DAYS)
    end = date.fromisoformat(max(days)) + timedelta(days=GIT_DATE_BUFFER_DAYS)
    return start.isoformat(), end.isoformat()


def _open_repo(path: str) -> dict[str, Any]:
    checked = validate_git_repo(path)
    if not checked["ok"]:
        return {
            "ok": False,
            "root": None,
            "warning": checked["message"] or MSG_QUERY_FAILED,
        }
    return {"ok": True, "root": Path(checked["root"]), "warning": ""}


def _log_commits(repo: Path, extra_args: list[str]) -> dict[str, Any]:
    args = [
        "log",
        "--no-merges",
        f"--format={LOG_FORMAT}",
        "--numstat",
        *extra_args,
    ]
    result = _run_git(repo, args)
    if not result["ok"]:
        warning = result["message"]
        if result["code"] == "git_error":
            warning = MSG_QUERY_FAILED
        return {"ok": False, "commits": [], "warning": warning}
    return {"ok": True, "commits": parse_git_log(result["stdout"]), "warning": ""}


def list_commits(
    path: str,
    dates: list[str],
    *,
    only_my_commits: bool = True,
    author_names: str = "",
    author_emails: str = "",
) -> dict[str, Any]:
    """按本地日期列出只读提交元数据。"""
    opened = _open_repo(path)
    if not opened["ok"]:
        return {"ok": False, "commits": [], "warning": opened["warning"]}
    repo = opened["root"]
    assert repo is not None
    window = _since_until(dates)
    if window is None:
        return {"ok": True, "commits": [], "warning": ""}
    names, emails, has_identity = resolve_author_filters(
        repo, author_names, author_emails
    )
    warning = ""
    if only_my_commits and not has_identity:
        return {"ok": True, "commits": [], "warning": MSG_NO_AUTHOR}
    logged = _log_commits(
        repo,
        ["--all", f"--since={window[0]}", f"--until={window[1]}"],
    )
    if not logged["ok"]:
        return logged
    wanted = set(_normalize_dates(dates))
    selected: list[dict[str, Any]] = []
    for item in logged["commits"]:
        if item["date"] not in wanted:
            continue
        if only_my_commits and not commit_matches_author(
            item["author_name"], item["author_email"], names, emails
        ):
            continue
        selected.append(_public_commit(item))
    return {"ok": True, "commits": selected, "warning": warning}


def list_commit_dates(
    path: str,
    dates: list[str],
    *,
    only_my_commits: bool = True,
    author_names: str = "",
    author_emails: str = "",
) -> dict[str, Any]:
    listed = list_commits(
        path,
        dates,
        only_my_commits=only_my_commits,
        author_names=author_names,
        author_emails=author_emails,
    )
    counts: dict[str, int] = {}
    for item in listed["commits"]:
        day = str(item.get("date") or "")
        if not day:
            continue
        counts[day] = counts.get(day, 0) + 1
    return {
        "ok": listed["ok"],
        "counts": counts,
        "warning": listed["warning"],
    }


def load_commits_by_hashes(
    path: str,
    hashes: list[str],
    *,
    dates: list[str] | None = None,
    only_my_commits: bool = False,
    author_names: str = "",
    author_emails: str = "",
) -> dict[str, Any]:
    """按 hash 从绑定仓库重读元数据，忽略无效或不属于该仓库的提交。"""
    opened = _open_repo(path)
    if not opened["ok"]:
        return {"ok": False, "commits": [], "warning": opened["warning"]}
    repo = opened["root"]
    assert repo is not None
    names, emails, has_identity = resolve_author_filters(
        repo, author_names, author_emails
    )
    if only_my_commits and not has_identity:
        return {"ok": True, "commits": [], "warning": MSG_NO_AUTHOR}
    wanted_dates = set(_normalize_dates(dates or []))
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in hashes:
        commit_hash = str(raw or "").strip()
        if not is_git_hash(commit_hash) or commit_hash.lower() in seen:
            continue
        logged = _log_commits(repo, ["-1", commit_hash])
        if not logged["ok"] or not logged["commits"]:
            continue
        item = logged["commits"][0]
        if not item["hash"].lower().startswith(commit_hash.lower()):
            continue
        if item["hash"].lower() in seen:
            continue
        if wanted_dates and item["date"] not in wanted_dates:
            continue
        if only_my_commits and not commit_matches_author(
            item["author_name"], item["author_email"], names, emails
        ):
            continue
        seen.add(item["hash"].lower())
        seen.add(commit_hash.lower())
        selected.append(_public_commit(item))
    return {"ok": True, "commits": selected, "warning": ""}
