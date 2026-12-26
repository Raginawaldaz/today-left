"""按账号持有保险库锁，并串行化账户表读写，避免多进程互相覆盖。"""

from __future__ import annotations

import hashlib
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from typing import Any

from app.core.logging_setup import get_logger
from app.core.paths import data_dir

WINDOWS_PLATFORM = "win32"
ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0
WAIT_ABANDONED = 0x00000080
WAIT_INFINITE = 0xFFFFFFFF
SCOPE_HASH_LEN = 32
VAULT_BUSY_MESSAGE = "该账户已在其他窗口打开"
STORE_LOCK_TIMEOUT_MESSAGE = "账户表正忙，请稍后重试"


class VaultBusyError(Exception):
    """该账户的保险库已被其他进程打开。"""


class StoreLockError(Exception):
    """账户表短锁获取失败。"""


class VaultLock:
    """持有某个账户保险库的进程锁；释放前其他进程不能登录该账户。"""

    def __init__(self, account_id: str, closer: Any) -> None:
        self.account_id = account_id
        self._closer = closer
        self._released = False

    def release(self) -> None:
        """释放锁。重复调用无副作用。"""
        with _held_guard:
            if self._released:
                return
            self._released = True
            current = _held_locks.get(self.account_id)
            if current is self:
                del _held_locks[self.account_id]
            closer = self._closer
            self._closer = None
        if closer is not None:
            closer()


_held_guard = threading.RLock()
_held_locks: dict[str, VaultLock] = {}
_store_thread_lock = threading.RLock()


def vault_busy_message() -> str:
    """返回账户已被其他窗口打开时的提示。"""
    return VAULT_BUSY_MESSAGE


def acquire_vault_lock(account_id: str) -> VaultLock | None:
    """尝试独占指定账户的保险库。

    Args:
        account_id: 账户标识。

    Returns:
        抢到锁时返回锁对象；已被其他进程占用时返回 None。
        同一进程已持有该账户锁时，返回已持有的锁。
    """
    key = str(account_id or "").strip()
    if not key:
        return None
    with _held_guard:
        existing = _held_locks.get(key)
        if existing is not None and not existing._released:
            return existing
        acquired = _try_os_lock(_vault_mutex_name(key))
        if acquired is None:
            return None
        lock = VaultLock(key, acquired)
        _held_locks[key] = lock
        return lock


def release_vault_lock(lock: VaultLock | None) -> None:
    """释放保险库锁；传入空值时不做任何事。"""
    if lock is None:
        return
    with _held_guard:
        current = _held_locks.get(lock.account_id)
        if current is lock:
            del _held_locks[lock.account_id]
        lock.release()


@contextmanager
def store_write_lock() -> Iterator[None]:
    """串行化账户表的读改写。同一线程可重入。"""
    with _store_thread_lock:
        releaser = _acquire_store_os_lock()
        try:
            yield
        finally:
            releaser()


def _data_scope() -> str:
    digest = hashlib.sha256(str(data_dir()).encode("utf-8")).hexdigest()
    return digest[:SCOPE_HASH_LEN]


def _vault_mutex_name(account_id: str) -> str:
    account_digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:SCOPE_HASH_LEN]
    return f"Local\\today-left.vault.{_data_scope()}.{account_digest}"


def _store_mutex_name() -> str:
    return f"Local\\today-left.store.{_data_scope()}"


def _try_os_lock(name: str) -> Any:
    if sys.platform == WINDOWS_PLATFORM:
        return _try_windows_mutex(name, wait=False)
    return _try_file_lock(name, wait=False)


def _acquire_store_os_lock() -> Any:
    if sys.platform == WINDOWS_PLATFORM:
        closer = _try_windows_mutex(_store_mutex_name(), wait=True)
    else:
        closer = _try_file_lock(_store_mutex_name(), wait=True)
    if closer is None:
        get_logger().error("accounts_store_lock_failed")
        raise StoreLockError(STORE_LOCK_TIMEOUT_MESSAGE)
    return closer


def _try_windows_mutex(name: str, *, wait: bool) -> Any:
    kernel32 = _kernel32()
    handle = kernel32.CreateMutexW(None, False, name)
    last_error = _last_error()
    if not handle:
        get_logger().error("named_mutex_create_failed")
        return None
    if wait:
        wait_result = int(kernel32.WaitForSingleObject(handle, WAIT_INFINITE))
        if wait_result not in (WAIT_OBJECT_0, WAIT_ABANDONED):
            kernel32.CloseHandle(handle)
            get_logger().error("named_mutex_wait_failed")
            return None

        def _release_owned() -> None:
            kernel32.ReleaseMutex(handle)
            kernel32.CloseHandle(handle)

        return _release_owned

    already_exists = last_error == ERROR_ALREADY_EXISTS
    if already_exists:
        kernel32.CloseHandle(handle)
        return None

    def _release_exists() -> None:
        kernel32.CloseHandle(handle)

    return _release_exists


def _kernel32() -> Any:
    import ctypes

    kernel32: Any = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
    kernel32.ReleaseMutex.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _last_error() -> int:
    import ctypes

    return int(ctypes.get_last_error())


def _try_file_lock(name: str, *, wait: bool) -> Any:
    import os

    lock_dir = data_dir() / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    safe_name = hashlib.sha256(name.encode("utf-8")).hexdigest()
    path = lock_dir / f"{safe_name}.lock"
    flags = os.O_CREAT | os.O_RDWR
    fd = os.open(str(path), flags)
    try:
        _flock(fd, wait=wait)
    except OSError:
        os.close(fd)
        if wait:
            get_logger().error("file_lock_wait_failed")
        return None

    def _release_file() -> None:
        try:
            _funlock(fd)
        finally:
            os.close(fd)

    return _release_file


def _flock(fd: int, *, wait: bool) -> None:
    if sys.platform == WINDOWS_PLATFORM:
        raise OSError("windows uses named mutex")
    import fcntl

    mode = fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB
    fcntl.flock(fd, mode)


def _funlock(fd: int) -> None:
    if sys.platform == WINDOWS_PLATFORM:
        return
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_UN)
