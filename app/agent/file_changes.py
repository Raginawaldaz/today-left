"""Agent 执行前后各扫一次工作目录，找出这次新建和修改的文件。"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.logging_setup import get_logger
from app.services.folder_reader import scan_folder

CHANGE_CREATED = "created"
CHANGE_MODIFIED = "modified"
CHANGES_MAX = 50


@dataclass(frozen=True)
class FileChange:
    """一次执行里变动的文件。"""

    path: str
    source: str


@dataclass
class DirSnapshot:
    """目录快照：路径对应 (修改时间, 大小)。complete 为 False 时不能用来比较。"""

    files: dict[str, tuple[int, int]] = field(default_factory=dict)
    complete: bool = True


def take_snapshot(cwd: str) -> DirSnapshot:
    """扫描目录；目录不存在、文件太多或扫描超时都标记为不完整。"""
    scanned = scan_folder(cwd)
    if not scanned.complete:
        get_logger().error("file_snapshot_incomplete")
    return DirSnapshot(
        files={item.path: (item.mtime_ns, item.size) for item in scanned.entries},
        complete=scanned.complete,
    )


def diff_snapshots(before: DirSnapshot, after: DirSnapshot) -> list[FileChange]:
    """比较前后快照；新建的排前面，最多返回 CHANGES_MAX 个。"""
    if not (before.complete and after.complete):
        return []
    created = sorted(path for path in after.files if path not in before.files)
    modified = sorted(
        path
        for path, stamp in after.files.items()
        if path in before.files and before.files[path] != stamp
    )
    changes = [FileChange(path, CHANGE_CREATED) for path in created]
    changes.extend(FileChange(path, CHANGE_MODIFIED) for path in modified)
    return changes[:CHANGES_MAX]
