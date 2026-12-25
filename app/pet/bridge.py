"""macOS 桌宠连接主程序：写入本机端口与令牌，退出时删除。"""

from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path

from app.core.logging_setup import get_logger

MACOS_PLATFORM = "darwin"
BRIDGE_DIR_NAME = ".today-left"
BRIDGE_FILE_NAME = "bridge.json"
PET_TOKEN_HEADER = "x-today-left-pet"
FILE_MODE = 0o600

_active_token = ""
_active_port = 0


def bridge_path() -> Path:
    """返回桌宠读取的本机桥接文件路径。"""
    return Path.home() / BRIDGE_DIR_NAME / BRIDGE_FILE_NAME


def start_bridge(port: int) -> None:
    """在 macOS 上写入端口和随机令牌；其他系统不启用。"""
    global _active_token, _active_port
    if sys.platform != MACOS_PLATFORM:
        return
    token = secrets.token_urlsafe(32)
    path = bridge_path()
    payload = {"port": int(port), "token": token}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        handle = os.open(str(path), flags, FILE_MODE)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(payload, file)
        os.chmod(path, FILE_MODE)
    except OSError:
        get_logger().exception("pet_bridge_write_failed")
        _active_token = ""
        _active_port = 0
        return
    _active_token = token
    _active_port = int(port)


def stop_bridge() -> None:
    """清除内存令牌并删除桥接文件。"""
    global _active_token, _active_port
    _active_token = ""
    _active_port = 0
    if sys.platform != MACOS_PLATFORM:
        return
    path = bridge_path()
    try:
        path.unlink(missing_ok=True)
    except OSError:
        get_logger().exception("pet_bridge_remove_failed")


def pet_token_matches(token: str | None) -> bool:
    """判断请求是否携带当前桌宠令牌。"""
    if not _active_token or not token:
        return False
    return secrets.compare_digest(_active_token, token)


def activate_bridge_for_tests(port: int, token: str) -> None:
    """测试用：在当前进程启用桌宠令牌，不写用户目录。"""
    global _active_token, _active_port
    _active_token = token
    _active_port = int(port)


def clear_bridge_for_tests() -> None:
    """测试用：关闭桌宠令牌。"""
    global _active_token, _active_port
    _active_token = ""
    _active_port = 0
