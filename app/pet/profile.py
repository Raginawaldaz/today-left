"""自定义桌宠形象：读写名字和四态图片，并给出当前应显示的图片与台词。"""

from __future__ import annotations

import base64
import json
import os
import struct
import threading
from dataclasses import dataclass
from pathlib import Path

from app.core.logging_setup import get_logger
from app.core.paths import pet_custom_dir, static_dir
from app.pet.motion import SPRITE_DRAFT, SPRITE_HAPPY, SPRITE_IDLE, SPRITE_URGENT

PET_STATES = ("idle", "happy", "urgent", "draft")
DEFAULT_NAME = "小羊"
NAME_MAX_LEN = 8
IMAGE_SIZE = 360
IMAGE_MAX_BYTES = 1 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PNG_IHDR_MIN_LEN = 24
IDLE_STATE = "idle"
PROFILE_FILE_NAME = "profile.json"
DATA_URL_PREFIX = "data:image/png;base64,"

SPRITE_TO_STATE = {
    SPRITE_IDLE: "idle",
    SPRITE_HAPPY: "happy",
    SPRITE_URGENT: "urgent",
    SPRITE_DRAFT: "draft",
}

DEFAULT_PETTED_LINES = (
    "咩哈哈~ 摸头好舒服!",
    "再挠挠下巴嘛~",
    "被顺毛了，干劲 +100!",
    "呼噜呼噜~ 最喜欢你!",
)
CUSTOM_PETTED_LINES = (
    "嘿嘿~ 摸头好舒服!",
    "再挠挠下巴嘛~",
    "被顺毛了，干劲 +100!",
    "呼噜呼噜~ 最喜欢你!",
)
DEFAULT_WELCOME = "咩~ 懒羊羊来啦!"
DEFAULT_BACK = "咩~ 我回来啦!"
DEFAULT_SPIN = "转圈圈~ 咩!"
DEFAULT_WAKE = "咩?! 我没睡着!"
HIDE_LABEL = "隐藏桌宠"
SHOW_LABEL = "显示桌宠"
CUSTOM_BACK = "我回来啦!"
CUSTOM_SPIN = "转圈圈~"
CUSTOM_WAKE = "欸?! 我没睡着!"

_revision = 0
_revision_lock = threading.Lock()


@dataclass(frozen=True)
class PetText:
    """桌宠当前使用的名字、菜单文案和反应台词。"""

    name: str
    hide_label: str
    show_label: str
    welcome: str
    back: str
    spin: str
    wake: str
    petted_lines: tuple[str, ...]


def revision() -> int:
    """返回当前形象版本号；保存或重置后加一。"""
    with _revision_lock:
        return _revision


def load_name() -> str:
    """读取桌宠名字；文件缺失、损坏或内容非法时返回默认名。"""
    path = _profile_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEFAULT_NAME
    except (OSError, json.JSONDecodeError, UnicodeError):
        get_logger().exception("pet_profile_read_failed")
        return DEFAULT_NAME
    if not isinstance(payload, dict):
        return DEFAULT_NAME
    raw = payload.get("name")
    if not isinstance(raw, str):
        return DEFAULT_NAME
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > NAME_MAX_LEN:
        return DEFAULT_NAME
    return cleaned


def save_name(name: str) -> None:
    """保存桌宠名字；去空格后留空则恢复默认名。

    Args:
        name: 用户输入的名字。

    Raises:
        ValueError: 去空格后超过长度上限。
    """
    cleaned = _normalize_name(name)
    _write_json(_profile_path(), {"name": cleaned})
    _bump_revision()


def custom_image_path(state: str) -> Path | None:
    """返回已保存的自定义状态图路径；尚未上传时返回 None。"""
    _require_state(state)
    path = _image_path(state)
    if path.is_file():
        return path
    return None


def is_customized() -> bool:
    """上传了待机图，或名字不是默认小羊时，视为已经自定义。"""
    return custom_image_path(IDLE_STATE) is not None or load_name() != DEFAULT_NAME


def sprite_path(sprite: str) -> Path:
    """按表情文件名返回应加载的图片路径。

    有自定义待机图时，对应状态图缺失则回退到用户待机图；否则用内置小羊。
    """
    builtin = _builtin_sprite_path(sprite)
    idle_custom = custom_image_path(IDLE_STATE)
    if idle_custom is None:
        return builtin
    state = SPRITE_TO_STATE.get(sprite, IDLE_STATE)
    custom = custom_image_path(state)
    if custom is not None:
        return custom
    return idle_custom


def builtin_sprite_path(sprite: str) -> Path:
    """返回内置小羊表情图路径。"""
    return _builtin_sprite_path(sprite)


def save_image(state: str, data: bytes) -> None:
    """校验并保存一张 360x360 的 PNG 状态图。

    Args:
        state: idle / happy / urgent / draft。
        data: PNG 文件字节。

    Raises:
        ValueError: 状态未知、图片不合规，或非待机图缺少待机图。
    """
    _require_state(state)
    _validate_png(data)
    if state != IDLE_STATE and custom_image_path(IDLE_STATE) is None:
        raise ValueError("请先上传待机图")
    _write_bytes(_image_path(state), data)
    _bump_revision()


def reset_profile() -> None:
    """删除自定义图片和名字，恢复默认小羊。"""
    folder = pet_custom_dir()
    try:
        if folder.is_dir():
            for state in PET_STATES:
                _unlink_if_exists(_image_path(state))
            _unlink_if_exists(_profile_path())
            for leftover in folder.glob("*.tmp"):
                _unlink_if_exists(leftover)
    except OSError:
        get_logger().exception("pet_profile_reset_failed")
        raise
    _bump_revision()


def pet_text() -> PetText:
    """按是否自定义返回当前台词和菜单文字。"""
    name = load_name()
    hide_label = HIDE_LABEL
    show_label = SHOW_LABEL
    if not is_customized():
        return PetText(
            name=name,
            hide_label=hide_label,
            show_label=show_label,
            welcome=DEFAULT_WELCOME,
            back=DEFAULT_BACK,
            spin=DEFAULT_SPIN,
            wake=DEFAULT_WAKE,
            petted_lines=DEFAULT_PETTED_LINES,
        )
    return PetText(
        name=name,
        hide_label=hide_label,
        show_label=show_label,
        welcome=f"{name}来啦!",
        back=CUSTOM_BACK,
        spin=CUSTOM_SPIN,
        wake=CUSTOM_WAKE,
        petted_lines=CUSTOM_PETTED_LINES,
    )


def profile_payload() -> dict[str, object]:
    """返回设置页需要的名字、是否自定义和图片 data URL。"""
    images: dict[str, str | None] = {}
    for state in PET_STATES:
        images[state] = image_data_url(state)
    return {
        "name": load_name(),
        "customized": is_customized(),
        "images": images,
    }


def image_data_url(state: str) -> str | None:
    """把已保存的自定义图编成 data URL；没有该图时返回 None。"""
    path = custom_image_path(state)
    if path is None:
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        get_logger().exception("pet_profile_image_read_failed state=%s", state)
        return None
    encoded = base64.b64encode(raw).decode("ascii")
    return f"{DATA_URL_PREFIX}{encoded}"


def card_profile(known_revision: int) -> dict[str, object]:
    """给今日卡片返回形象；版本未变时只带回版本号。"""
    current = revision()
    if known_revision == current:
        return {"revision": current}
    idle = custom_image_path(IDLE_STATE)
    avatar = image_data_url(IDLE_STATE) if idle is not None else None
    return {
        "revision": current,
        "name": load_name(),
        "avatar": avatar,
    }


def _normalize_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned:
        return DEFAULT_NAME
    if len(cleaned) > NAME_MAX_LEN:
        raise ValueError(f"名字最长 {NAME_MAX_LEN} 个字")
    return cleaned


def _require_state(state: str) -> None:
    if state not in PET_STATES:
        raise ValueError("未知的桌宠状态")


def _validate_png(data: bytes) -> None:
    if not data:
        raise ValueError("图片内容为空")
    if len(data) > IMAGE_MAX_BYTES:
        raise ValueError("图片不能超过 1MB")
    if len(data) < PNG_IHDR_MIN_LEN or not data.startswith(PNG_MAGIC):
        raise ValueError("请上传 PNG 图片")
    if data[12:16] != b"IHDR":
        raise ValueError("请上传 PNG 图片")
    width, height = struct.unpack(">II", data[16:24])
    if width != IMAGE_SIZE or height != IMAGE_SIZE:
        raise ValueError("图片尺寸须为 360x360")


def _profile_path() -> Path:
    return pet_custom_dir() / PROFILE_FILE_NAME


def _image_path(state: str) -> Path:
    return pet_custom_dir() / f"{state}.png"


def _builtin_sprite_path(sprite: str) -> Path:
    name = sprite if sprite in SPRITE_TO_STATE else SPRITE_IDLE
    return static_dir() / "pet" / f"{name}.png"


def _write_json(path: Path, payload: dict[str, str]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    _write_bytes(path, encoded)


def _write_bytes(path: Path, data: bytes) -> None:
    folder = pet_custom_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(path.name + ".tmp")
        tmp_path.write_bytes(data)
        os.replace(tmp_path, path)
    except OSError:
        get_logger().exception("pet_profile_write_failed path=%s", path)
        raise


def _unlink_if_exists(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return


def _bump_revision() -> None:
    global _revision
    with _revision_lock:
        _revision += 1
