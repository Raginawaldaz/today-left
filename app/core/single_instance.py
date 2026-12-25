"""单实例保护：同一时间只允许一个 today-left 进程，再次启动时唤起已运行的窗口。"""

from __future__ import annotations

import ctypes
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

from app.core.logging_setup import get_logger

WINDOWS_PLATFORM = "win32"
MUTEX_NAME = "Local\\today-left.instance"
SHOW_EVENT_NAME = "Local\\today-left.show"
ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0 = 0
LISTEN_POLL_MS = 500
LISTENER_JOIN_S = 2.0


class _Win32:
    """kernel32 里单实例用到的几个调用。单独封装，方便测试时替换。"""

    def __init__(self) -> None:
        # ctypes.WinDLL 仅存在于 Windows，类型检查器看不到
        kernel32: Any = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateEventW.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel32.CreateEventW.restype = ctypes.c_void_p
        kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenEventW.restype = ctypes.c_void_p
        kernel32.SetEvent.argtypes = [ctypes.c_void_p]
        kernel32.SetEvent.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = wintypes.BOOL
        self._kernel32 = kernel32

    def create_mutex(self, name: str) -> tuple[int | None, bool]:
        """创建命名互斥锁。返回句柄，以及这个名字此前是否已被别的进程创建。"""
        handle = self._kernel32.CreateMutexW(None, False, name)
        already_exists = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
        return handle, already_exists

    def create_event(self, name: str) -> int | None:
        """创建（或打开已存在的）自动复位命名事件。"""
        return self._kernel32.CreateEventW(None, False, False, name)

    def open_event(self, name: str) -> int | None:
        """打开已存在的命名事件；不存在时返回 None。"""
        return self._kernel32.OpenEventW(EVENT_MODIFY_STATE | SYNCHRONIZE, False, name)

    def set_event(self, handle: int) -> None:
        self._kernel32.SetEvent(handle)

    def wait(self, handle: int, timeout_ms: int) -> bool:
        """等待事件。被触发返回 True，超时或出错返回 False。"""
        return int(self._kernel32.WaitForSingleObject(handle, timeout_ms)) == WAIT_OBJECT_0

    def close(self, handle: int) -> None:
        self._kernel32.CloseHandle(handle)


def _win32() -> _Win32 | None:
    """Windows 上返回 kernel32 封装，其他平台返回 None。"""
    if sys.platform != WINDOWS_PLATFORM:
        return None
    return _Win32()


class InstanceLock:
    """持有单实例互斥锁；进程存活期间一直保持，退出时由系统自动回收。"""

    def __init__(self, win32: _Win32 | None, mutex: int | None, show_event: int | None) -> None:
        self._win32 = win32
        self._mutex = mutex
        self._show_event = show_event

    def release(self) -> None:
        """主动释放锁。重复调用无副作用。"""
        win32 = self._win32
        if win32 is None:
            return
        for handle in (self._show_event, self._mutex):
            if handle:
                win32.close(handle)
        self._show_event = None
        self._mutex = None


def acquire_instance_lock() -> InstanceLock | None:
    """抢占单实例锁。

    Returns:
        抢到（或当前平台不需要保护）时返回锁对象；已有实例在运行时返回 None。
    """
    win32 = _win32()
    if win32 is None:
        return InstanceLock(None, None, None)
    mutex, already_exists = win32.create_mutex(MUTEX_NAME)
    if not mutex:
        # 创建失败时放行，宁可多开也不能让程序打不开
        get_logger().error("single_instance_mutex_failed")
        return InstanceLock(None, None, None)
    if already_exists:
        win32.close(mutex)
        return None
    # 先把事件建好，这样后到的实例在本进程窗口还没出来时发的信号也不会丢
    show_event = win32.create_event(SHOW_EVENT_NAME)
    return InstanceLock(win32, mutex, show_event)


def notify_running_instance() -> bool:
    """通知已运行的实例把窗口显示出来。成功发出信号返回 True。"""
    win32 = _win32()
    if win32 is None:
        return False
    handle = win32.open_event(SHOW_EVENT_NAME)
    if not handle:
        return False
    try:
        win32.set_event(handle)
    finally:
        win32.close(handle)
    return True


class ShowRequestListener:
    """后台线程：等待“显示窗口”信号，收到就调用回调。"""

    def __init__(self, on_show: Callable[[], None]) -> None:
        self._on_show = on_show
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """开始监听。非 Windows 或已经在监听时不做任何事。"""
        if self._thread is not None and self._thread.is_alive():
            return
        win32 = _win32()
        if win32 is None:
            return
        handle = win32.create_event(SHOW_EVENT_NAME)
        if not handle:
            get_logger().error("single_instance_event_failed")
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            args=(win32, handle),
            name="today-left-show-request",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """停止监听并等待线程结束。"""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(LISTENER_JOIN_S)
        self._thread = None

    def _run(self, win32: _Win32, handle: int) -> None:
        try:
            while not self._stop.is_set():
                if not win32.wait(handle, LISTEN_POLL_MS):
                    continue
                self._dispatch()
        finally:
            win32.close(handle)

    def _dispatch(self) -> None:
        try:
            self._on_show()
        except Exception:
            get_logger().exception("single_instance_show_failed")
