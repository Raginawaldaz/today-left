"""只读扫描用户关联的普通文件夹，按修改日期列出文件，不读取文件内容。"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app.services.git_reader import validate_git_repo

SCAN_MAX_DEPTH = 6
SCAN_MAX_FILES = 20000
SCAN_BUDGET_SECONDS = 4.0
LIST_MAX_FILES = 200
FILE_ATTRIBUTE_HIDDEN = 0x2
SKIP_DIR_NAMES = frozenset(
    {
        "node_modules",
        "__pycache__",
        "venv",
        "env",
        "dist",
        "build",
        "site-packages",
        "$recycle.bin",
        "system volume information",
    }
)
SKIP_SUFFIXES = frozenset({".lnk", ".url", ".tmp", ".temp", ".crdownload", ".part", ".ini"})
SKIP_FILE_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})
OFFICE_TEMP_PREFIX = "~$"

KIND_NEW = "created"
KIND_MODIFIED = "modified"

MSG_FOLDER_MISSING = "文件夹不存在或已移动"
MSG_TOO_MANY = "文件太多，只列出了一部分，请换一个更具体的文件夹"
MSG_SCAN_SLOW = "文件夹太大，扫描中途停止，请换一个更具体的文件夹"


@dataclass(frozen=True)
class FileEntry:
    """扫描到的一个文件。"""

    path: str
    rel: str
    name: str
    date: str
    kind: str
    mtime_ns: int
    size: int


@dataclass
class ScanResult:
    """一次扫描的结果。complete 为 False 表示触顶后提前停止。"""

    entries: list[FileEntry] = field(default_factory=list)
    complete: bool = True
    warning: str = ""


def resolve_folder(path: str) -> Path | None:
    """路径是已存在的目录时返回规范化路径。"""
    text = str(path or "").strip()
    if not text or "\x00" in text:
        return None
    try:
        resolved = Path(text).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    if not resolved.is_dir():
        return None
    return resolved


def validate_folder(path: str) -> dict[str, str | bool]:
    """确认目录存在；是 Git 工作区时返回仓库根目录，否则返回目录本身。"""
    if not str(path or "").strip():
        return {"ok": False, "path": "", "message": "请填写文件夹路径"}
    folder = resolve_folder(path)
    if folder is None:
        return {"ok": False, "path": "", "message": MSG_FOLDER_MISSING}
    checked = validate_git_repo(str(folder))
    if checked["ok"]:
        return {"ok": True, "path": str(checked["root"] or checked["path"]), "message": ""}
    return {"ok": True, "path": str(folder), "message": ""}


def folder_kind(path: str) -> str:
    """返回 git、folder 或 missing。"""
    folder = resolve_folder(path)
    if folder is None:
        return "missing"
    if validate_git_repo(str(folder))["ok"]:
        return "git"
    return "folder"


def same_path(left: str, right: str) -> bool:
    """比较两个路径是否指向同一位置。"""
    if not left or not right:
        return False
    return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))


def is_inside(root: Path, target: Path) -> bool:
    """target 是否位于 root 之内。"""
    try:
        target.relative_to(root)
    except ValueError:
        return False
    return True


def _is_hidden(path: Path, name: str, stat_result: os.stat_result | None) -> bool:
    if name.startswith("."):
        return True
    if sys.platform != "win32":
        return False
    if stat_result is None:
        try:
            stat_result = path.stat()
        except OSError:
            return False
    attrs = int(getattr(stat_result, "st_file_attributes", 0))
    return bool(attrs & FILE_ATTRIBUTE_HIDDEN)


def skip_file_name(name: str) -> bool:
    """文件名是否属于临时、快捷方式或系统文件。"""
    lowered = name.casefold()
    if name.startswith(OFFICE_TEMP_PREFIX) or lowered in SKIP_FILE_NAMES:
        return True
    return Path(lowered).suffix in SKIP_SUFFIXES


def _skip_dir(name: str) -> bool:
    return name.startswith(".") or name.casefold() in SKIP_DIR_NAMES


def _local_day(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).date().isoformat()


def _birth_timestamp(stat_result: os.stat_result) -> float | None:
    birth = getattr(stat_result, "st_birthtime", None)
    if birth is not None:
        return float(birth)
    if sys.platform == "win32":
        return float(stat_result.st_ctime)
    return None


def _entry_for(root: Path, full: Path, stat_result: os.stat_result) -> FileEntry:
    modified_day = _local_day(stat_result.st_mtime)
    birth = _birth_timestamp(stat_result)
    kind = KIND_MODIFIED
    if birth is not None and _local_day(birth) == modified_day:
        kind = KIND_NEW
    try:
        rel = full.relative_to(root).as_posix()
    except ValueError:
        rel = full.name
    return FileEntry(
        path=str(full),
        rel=rel,
        name=full.name,
        date=modified_day,
        kind=kind,
        mtime_ns=int(stat_result.st_mtime_ns),
        size=int(stat_result.st_size),
    )


def scan_folder(path: str) -> ScanResult:
    """遍历目录，返回全部可见文件；触顶后停止并标记不完整。"""
    root = resolve_folder(path)
    result = ScanResult()
    if root is None:
        result.complete = False
        result.warning = MSG_FOLDER_MISSING
        return result
    deadline = time.monotonic() + SCAN_BUDGET_SECONDS
    pending: list[tuple[Path, int]] = [(root, 0)]
    while pending:
        folder, depth = pending.pop()
        try:
            children = list(os.scandir(folder))
        except OSError:
            continue
        for child in children:
            if time.monotonic() > deadline:
                result.complete = False
                result.warning = MSG_SCAN_SLOW
                return result
            reason = _visit(root, child, depth, pending, result)
            if reason:
                result.complete = False
                result.warning = reason
                return result
    return result


def _visit(
    root: Path,
    child: os.DirEntry,
    depth: int,
    pending: list[tuple[Path, int]],
    result: ScanResult,
) -> str:
    """处理一个目录项；需要中止扫描时返回提示文字。"""
    name = child.name
    try:
        if child.is_symlink():
            return ""
        if child.is_dir(follow_symlinks=False):
            if depth < SCAN_MAX_DEPTH and not _skip_dir(name):
                pending.append((Path(child.path), depth + 1))
            return ""
        if not child.is_file(follow_symlinks=False) or skip_file_name(name):
            return ""
        stat_result = child.stat(follow_symlinks=False)
    except OSError:
        return ""
    full = Path(child.path)
    if _is_hidden(full, name, stat_result):
        return ""
    if len(result.entries) >= SCAN_MAX_FILES:
        return MSG_TOO_MANY
    result.entries.append(_entry_for(root, full, stat_result))
    return ""


def list_folder_files(
    path: str,
    dates: list[str],
    *,
    exclude_paths: set[str] | None = None,
) -> dict[str, object]:
    """列出所选日期内新建或修改过的文件，最新的在前。"""
    wanted = {str(item)[:10] for item in dates}
    scanned = scan_folder(path)
    skipped = {os.path.normcase(os.path.normpath(item)) for item in (exclude_paths or set())}
    files = [
        entry
        for entry in scanned.entries
        if entry.date in wanted
        and os.path.normcase(os.path.normpath(entry.path)) not in skipped
    ]
    files.sort(key=lambda item: (item.date, item.mtime_ns), reverse=True)
    warning = scanned.warning
    if len(files) > LIST_MAX_FILES:
        files = files[:LIST_MAX_FILES]
        warning = warning or MSG_TOO_MANY
    return {"ok": warning != MSG_FOLDER_MISSING, "files": files, "warning": warning}


def count_folder_files_by_day(
    path: str,
    days: set[str],
    *,
    exclude_paths: set[str] | None = None,
) -> dict[str, int]:
    """统计各日期内改动过的文件数。"""
    scanned = scan_folder(path)
    skipped = {os.path.normcase(os.path.normpath(item)) for item in (exclude_paths or set())}
    counts: dict[str, int] = {}
    for entry in scanned.entries:
        if entry.date not in days:
            continue
        if os.path.normcase(os.path.normpath(entry.path)) in skipped:
            continue
        counts[entry.date] = counts.get(entry.date, 0) + 1
    return counts


def file_entry_in_folder(root_path: str, rel: str) -> FileEntry | None:
    """按相对路径取回文件信息；越出目录或不是可见文件时返回 None。"""
    root = resolve_folder(root_path)
    text = str(rel or "").strip()
    if root is None or not text or "\x00" in text:
        return None
    try:
        full = (root / text).resolve()
    except (OSError, RuntimeError):
        return None
    if not is_inside(root, full) or not full.is_file() or skip_file_name(full.name):
        return None
    try:
        relative_parts = full.relative_to(root).parts[:-1]
        stat_result = full.stat()
    except (OSError, ValueError):
        return None
    if any(_skip_dir(part) for part in relative_parts):
        return None
    if _is_hidden(full, full.name, stat_result):
        return None
    return _entry_for(root, full, stat_result)
