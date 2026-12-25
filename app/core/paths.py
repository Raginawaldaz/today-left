"""资源目录与数据目录。源码数据在项目 data；打包 exe 在固定盘根目录查找或创建 today-left/data。"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

DATA_DIR_NAME = "data"
APP_DIR_NAME = "app"
RUN_FILE_NAME = "run.py"
PROJECT_DIR_NAME = "today-left"
ICON_FILE_NAME = "icon.ico"
REMEMBER_APP_NAME = "today-left"
REMEMBER_FILE_NAME = "data_dir.txt"
SYSTEM_DRIVE_LETTER = "C"
PREFERRED_DRIVE_LETTER = "D"
DRIVE_TYPE_FIXED = 3
DRIVE_LETTER_COUNT = 26
DRIVE_LETTER_FIRST = "A"
DRIVE_LETTER_LAST_BEFORE_C = "B"
DRIVE_LETTER_FIRST_AFTER_D = "E"
DRIVE_LETTER_LAST = "Z"


def is_frozen() -> bool:
    """当前是否为 PyInstaller 打包后的运行环境。"""
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """返回静态资源所在目录。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def static_dir() -> Path:
    """返回前端静态文件目录。"""
    return resource_dir() / "static"


def icon_path() -> Path:
    """返回窗口、托盘和打包使用的图标路径。"""
    return resource_dir() / ICON_FILE_NAME


def project_root() -> Path:
    """返回源码项目根目录。"""
    return Path(__file__).resolve().parent.parent.parent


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


def pet_state_path() -> Path:
    """返回桌宠窗口位置、显隐与是否启用的状态路径，不含任务内容。"""
    return data_dir() / "pet.json"


def pet_custom_dir() -> Path:
    """返回自定义桌宠图片和名字的目录，不含任务内容。"""
    return data_dir() / "pet_custom"


def remember_login_path() -> Path:
    """返回记住登录凭据的加密文件路径。"""
    return data_dir() / "remember_login.bin"


def _resolve_persistent_data_dir() -> Path:
    if not is_frozen():
        discovered = _discovered_project_data_dir()
        if discovered is None:
            return (project_root() / DATA_DIR_NAME).resolve()
        write_remembered_data_dir(discovered)
        return discovered
    ensured = _ensure_today_left_data_dir()
    if ensured is not None:
        write_remembered_data_dir(ensured)
        return ensured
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


def _list_fixed_drive_roots() -> list[Path]:
    """返回本机固定本地盘的根路径；非 Windows 或查询失败时返回空列表。"""
    if sys.platform != "win32":
        return []
    try:
        kernel32 = ctypes.windll.kernel32
        bitmask = int(kernel32.GetLogicalDrives())
    except (AttributeError, OSError, ValueError):
        return []
    roots: list[Path] = []
    for index in range(DRIVE_LETTER_COUNT):
        if bitmask & (1 << index) == 0:
            continue
        letter = chr(ord(DRIVE_LETTER_FIRST) + index)
        root_text = f"{letter}:\\"
        try:
            drive_type = int(kernel32.GetDriveTypeW(root_text))
        except (AttributeError, OSError, ValueError):
            continue
        if drive_type == DRIVE_TYPE_FIXED:
            roots.append(Path(root_text))
    return roots


def _drive_letter(root: Path) -> str:
    """从真实盘根或测试用单字母目录名解析盘符。"""
    name = root.name
    if len(name) == 1 and name.isalpha():
        return name.upper()
    drive = root.drive
    if drive:
        return drive[0].upper()
    anchor = root.anchor
    if anchor:
        return anchor[0].upper()
    return ""


def _drive_sort_key(root: Path) -> tuple[int, int, str]:
    letter = _drive_letter(root)
    is_system_drive = 1 if letter == SYSTEM_DRIVE_LETTER else 0
    if letter == PREFERRED_DRIVE_LETTER:
        rank = 0
    elif letter and DRIVE_LETTER_FIRST_AFTER_D <= letter <= DRIVE_LETTER_LAST:
        rank = ord(letter) - ord(DRIVE_LETTER_FIRST_AFTER_D) + 1
    elif letter == DRIVE_LETTER_FIRST:
        rank = DRIVE_LETTER_COUNT
    elif letter == DRIVE_LETTER_LAST_BEFORE_C:
        rank = DRIVE_LETTER_COUNT + 1
    else:
        rank = DRIVE_LETTER_COUNT + 2
    return (is_system_drive, rank, letter)


def _ordered_drive_roots(roots: list[Path]) -> list[Path]:
    """非 C 盘在前且 D 优先，C 盘放在最后。"""
    return sorted(roots, key=_drive_sort_key)


def _today_left_root_on_drive(drive_root: Path) -> Path | None:
    """只检查盘根下 today-left 是否为目录，不读取其中内容。"""
    candidate = drive_root / PROJECT_DIR_NAME
    try:
        if candidate.is_dir():
            return candidate
    except OSError:
        return None
    return None


def _find_existing_today_left_root() -> Path | None:
    """按盘符顺序查找已存在的 today-left 目录。"""
    for drive_root in _ordered_drive_roots(_list_fixed_drive_roots()):
        found = _today_left_root_on_drive(drive_root)
        if found is not None:
            return found
    return None


def _preferred_create_root(roots: list[Path]) -> Path | None:
    """选择创建盘：第一个非 C 固定盘，否则 C 盘。"""
    ordered = _ordered_drive_roots(roots)
    for drive_root in ordered:
        if _drive_letter(drive_root) != SYSTEM_DRIVE_LETTER:
            return drive_root
    if ordered:
        return ordered[0]
    return None


def _ensure_dir(path: Path) -> bool:
    """确保路径是目录。已存在且为目录则复用；同名文件不覆盖。"""
    try:
        if path.is_dir():
            return True
        if path.exists():
            return False
        path.mkdir(parents=False, exist_ok=False)
        return True
    except FileExistsError:
        try:
            return path.is_dir()
        except OSError:
            return False
    except OSError:
        return False


def _ensure_data_under(root: Path) -> Path | None:
    """确保 today-left/data 存在；data 若被同名文件占用则失败。"""
    data_path = root / DATA_DIR_NAME
    if not _ensure_dir(data_path):
        return None
    try:
        return data_path.resolve()
    except OSError:
        return None


def _ensure_today_left_data_dir() -> Path | None:
    """查找或创建 today-left/data。找不到固定盘时返回 None。"""
    roots = _ordered_drive_roots(_list_fixed_drive_roots())
    if not roots:
        return None
    reused = _reuse_existing_today_left_data()
    if reused is not None:
        return reused
    # 创建前再确认一次，避免查找结束后目录刚出现又新建一份
    reused = _reuse_existing_today_left_data()
    if reused is not None:
        return reused
    if _existing_data_blocked_by_file():
        return None
    return _create_today_left_data(roots)


def _reuse_existing_today_left_data() -> Path | None:
    found = _find_existing_today_left_root()
    if found is None:
        return None
    return _ensure_data_under(found)


def _existing_data_blocked_by_file() -> bool:
    found = _find_existing_today_left_root()
    if found is None:
        return False
    data_path = found / DATA_DIR_NAME
    try:
        return data_path.exists() and not data_path.is_dir()
    except OSError:
        return False


def _create_today_left_data(roots: list[Path]) -> Path | None:
    preferred = _preferred_create_root(roots)
    create_order = list(roots)
    if preferred is not None and preferred in create_order:
        create_order.remove(preferred)
        create_order.insert(0, preferred)
    for drive_root in create_order:
        created = _create_today_left_on_drive(drive_root)
        if created is not None:
            return created
    return None


def _create_today_left_on_drive(drive_root: Path) -> Path | None:
    root = drive_root / PROJECT_DIR_NAME
    existing = _today_left_root_on_drive(drive_root)
    if existing is not None:
        return _ensure_data_under(existing)
    try:
        blocked = root.exists() and not root.is_dir()
    except OSError:
        return None
    if blocked:
        return None
    if not _ensure_dir(root):
        return None
    return _ensure_data_under(root)
