"""周报用到的关联文件夹：Git 仓库读提交，普通文件夹读改动文件。"""

from __future__ import annotations

from typing import Any

from app.core import db
from app.core.settings import load_git_authors
from app.services.doc_text import ContentBudget, is_readable
from app.services.folder_reader import (
    count_folder_files_by_day,
    file_entry_in_folder,
    folder_kind,
    list_folder_files,
    same_path,
)
from app.services.git_reader import list_commit_dates, list_commits, load_commits_by_hashes

UNASSIGNED_ID = 0
UNASSIGNED_NAME = "无项目"
MSG_FOLDER_GONE = "文件夹不存在或已移动"


def bound_folders() -> list[dict[str, Any]]:
    """所有已关联的文件夹；“无项目”用 id 0 表示，且不与项目重复。"""
    folders = [
        {
            "id": int(project["id"]),
            "name": str(project["name"]),
            "path": str(project.get("git_repo_path") or ""),
        }
        for project in db.list_git_bound_projects()
    ]
    loose = db.load_unassigned_folder()
    if loose and not any(same_path(loose, item["path"]) for item in folders):
        folders.append({"id": UNASSIGNED_ID, "name": UNASSIGNED_NAME, "path": loose})
    return folders


def folder_by_id(project_id: int) -> dict[str, Any] | None:
    for item in bound_folders():
        if item["id"] == int(project_id):
            return item
    return None


def collect_date_counts(
    days: list[str],
    *,
    only_my_commits: bool,
) -> tuple[dict[str, int], dict[str, int]]:
    """返回 (各日提交数, 各日改动文件数)。"""
    authors = load_git_authors()
    skip = db.list_done_task_file_paths()
    day_set = set(days)
    git_totals: dict[str, int] = {}
    file_totals: dict[str, int] = {}
    for folder in bound_folders():
        kind = folder_kind(folder["path"])
        if kind == "git":
            listed = list_commit_dates(
                folder["path"],
                days,
                only_my_commits=only_my_commits,
                author_names=authors["git_author_names"],
                author_emails=authors["git_author_emails"],
            )
            _add_counts(git_totals, listed["counts"] if listed["ok"] else {})
        elif kind == "folder":
            _add_counts(file_totals, count_folder_files_by_day(folder["path"], day_set, exclude_paths=skip))
    return git_totals, file_totals


def _add_counts(totals: dict[str, int], counts: dict[str, int]) -> None:
    for day, count in counts.items():
        totals[day] = totals.get(day, 0) + int(count)


def folders_for_dates(dates: list[str], *, only_my_commits: bool) -> list[dict[str, Any]]:
    """每个关联文件夹在所选日期内的提交或文件。"""
    authors = load_git_authors()
    skip = db.list_done_task_file_paths()
    result: list[dict[str, Any]] = []
    for folder in bound_folders():
        kind = folder_kind(folder["path"])
        item: dict[str, Any] = {
            "project_id": folder["id"],
            "project_name": folder["name"],
            "git_repo_path": folder["path"],
            "kind": kind if kind != "missing" else "folder",
            "warning": "",
            "commits": [],
            "files": [],
        }
        if kind == "missing":
            item["warning"] = MSG_FOLDER_GONE
        elif kind == "git":
            listed = list_commits(
                folder["path"],
                dates,
                only_my_commits=only_my_commits,
                author_names=authors["git_author_names"],
                author_emails=authors["git_author_emails"],
            )
            item["warning"] = listed.get("warning") or ""
            item["commits"] = listed.get("commits") or []
        else:
            listed = list_folder_files(folder["path"], dates, exclude_paths=skip)
            item["warning"] = str(listed["warning"] or "")
            item["files"] = [_folder_file_payload(entry) for entry in listed["files"]]
        result.append(item)
    return result


def _folder_file_payload(entry: Any) -> dict[str, Any]:
    return {
        "rel": entry.rel,
        "name": entry.name,
        "date": entry.date,
        "kind": entry.kind,
        "readable": is_readable(entry.name),
    }


def load_selected_commits(
    selections: list[Any],
    dates: list[str],
    *,
    only_my_commits: bool,
) -> list[dict[str, Any]]:
    """按勾选的 hash 重读提交；不属于该文件夹的会被忽略。"""
    authors = load_git_authors()
    loaded: list[dict[str, Any]] = []
    for item in selections:
        folder = folder_by_id(int(item.project_id))
        if folder is None or not folder["path"]:
            continue
        result = load_commits_by_hashes(
            folder["path"],
            list(item.hashes or []),
            dates=dates or None,
            only_my_commits=only_my_commits,
            author_names=authors["git_author_names"],
            author_emails=authors["git_author_emails"],
        )
        for commit in result.get("commits") or []:
            payload = dict(commit)
            payload["project_id"] = folder["id"]
            payload["project_name"] = folder["name"]
            loaded.append(payload)
    return loaded


def load_selected_files(
    selections: list[Any],
    dates: list[str],
    budget: ContentBudget | None,
) -> list[dict[str, Any]]:
    """按勾选重读文件夹里的文件；只认已关联文件夹内的文件，勾了读取内容才附摘录。"""
    wanted_dates = set(dates)
    loaded: list[dict[str, Any]] = []
    for item in selections:
        folder = folder_by_id(int(item.project_id))
        if folder is None or not folder["path"]:
            continue
        read_paths = set(item.read_paths or [])
        seen: set[str] = set()
        for rel in item.paths:
            entry = file_entry_in_folder(folder["path"], rel)
            if entry is None or entry.rel in seen:
                continue
            if wanted_dates and entry.date not in wanted_dates:
                continue
            seen.add(entry.rel)
            content = ""
            if budget is not None and rel in read_paths and is_readable(entry.name):
                content = budget.read(entry.path)
            loaded.append(
                {
                    "project_id": folder["id"],
                    "project_name": folder["name"],
                    "name": entry.name,
                    "date": entry.date,
                    "kind": entry.kind,
                    "content": content,
                }
            )
    return loaded


def attach_task_file_contents(
    tasks: list[dict[str, Any]],
    read_ids: list[int],
    budget: ContentBudget,
) -> None:
    """给已选任务里被勾选的关联文件补上文字摘录。"""
    wanted = {int(item) for item in read_ids}
    for task in tasks:
        for item in task.get("files") or []:
            if int(item["id"]) in wanted and is_readable(str(item["name"])):
                item["content"] = budget.read(str(item["path"]))
