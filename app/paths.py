"""资源目录与数据目录。打包后静态文件在 _MEIPASS，用户数据在项目 data。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DATA_DIR_NAME = "data"
APP_DIR_NAME = "app"
RUN_FILE_NAME = "run.py"
REMEMBER_APP_NAME = "today-left"
REMEMBER_FILE_NAME = "data_dir.txt"


def is_frozen() -> bool:
    """当前是否为 PyInstaller 打包后的运行环境。"""
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """返回静态资源所在目录。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent


def static_dir() -> Path:
    """返回前端静态文件目录。"""
    return resource_dir() / "static"


def project_root() -> Path:
    """返回源码项目根目录。"""
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """返回程序所在目录。打包时为 exe 目录，源码时为项目根。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return project_root()


def find_project_root(start: Path) -> Path | None:
    """从起始目录向上查找同时包含 run.py 和 app 的项目根。"""
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / RUN_FILE_NAME).is_file() and (candidate / APP_DIR_NAME).is_dir():
            return candidate
    return None


def remember_file() -> Path:
    """返回记录项目 data 绝对路径的记忆文件。"""
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / REMEMBER_APP_NAME / REMEMBER_FILE_NAME


def read_remembered_data_dir() -> Path | None:
    """读取已记住的 data 绝对路径；内容无效时返回 None。"""
    path = remember_file()
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    remembered = Path(raw)
    if not remembered.is_absolute():
        return None
    return remembered.resolve()


def write_remembered_data_dir(path: Path) -> None:
    """把 data 绝对路径写入记忆文件。"""
    remember = remember_file()
    try:
        remember.parent.mkdir(parents=True, exist_ok=True)
        remember.write_text(str(path.resolve()), encoding="utf-8")
    except OSError:
        # 记不住路径时仍继续使用已解析出的 data 目录
        return


def data_dir() -> Path:
    """返回用户数据目录，必要时创建并更新记忆路径。"""
    override = os.environ.get("TODAY_LEFT_DATA")
    if override:
        path = Path(override).resolve()
    else:
        path = _resolve_persistent_data_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    """返回旧版未加密 SQLite 路径。运行时不再读写该文件。"""
    return data_dir() / "today-left.db"


def config_path() -> Path:
    """返回旧版未加密配置路径。运行时不再读写该文件。"""
    return data_dir() / "config.json"


def accounts_path() -> Path:
    """返回本机账户表路径。"""
    return data_dir() / "accounts.json"


def vaults_dir() -> Path:
    """返回各账户加密保险库目录。"""
    path = data_dir() / "vaults"
    path.mkdir(parents=True, exist_ok=True)
    return path


def vault_path(account_id: str) -> Path:
    """返回指定账户的加密保险库路径。"""
    return vaults_dir() / f"{account_id}.bin"


def log_path() -> Path:
    """返回运行日志文件路径。"""
    return data_dir() / "today-left.log"


def _resolve_persistent_data_dir() -> Path:
    discovered = _discovered_project_data_dir()
    if discovered is not None:
        write_remembered_data_dir(discovered)
        return discovered
    remembered = read_remembered_data_dir()
    if remembered is not None and _can_use_data_dir(remembered):
        return remembered
    return (app_dir() / DATA_DIR_NAME).resolve()


def _discovered_project_data_dir() -> Path | None:
    if is_frozen():
        root = find_project_root(app_dir())
    else:
        root = project_root()
    if root is None:
        return None
    return (root / DATA_DIR_NAME).resolve()


def _can_use_data_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return path.is_dir()
