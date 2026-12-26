"""单实例保护：互斥锁、通知已运行实例、显示请求监听。"""

from __future__ import annotations

import sys
import threading
import uuid

import pytest

import run

from app.core import single_instance
from app.core.single_instance import (
    InstanceLock,
    ShowRequestListener,
    acquire_instance_lock,
    notify_running_instance,
)

WAIT_S = 3.0


class FakeWin32:
    """用内存字典模拟系统里的命名互斥锁和命名事件。"""

    def __init__(self) -> None:
        self.mutexes: set[str] = set()
        self.events: dict[str, threading.Event] = {}
        self._handles: dict[int, tuple[str, str]] = {}
        self.closed: list[int] = []
        self._next = 1

    def _new_handle(self, kind: str, name: str) -> int:
        handle = self._next
        self._next += 1
        self._handles[handle] = (kind, name)
        return handle

    def create_mutex(self, name: str) -> tuple[int | None, bool]:
        existed = name in self.mutexes
        self.mutexes.add(name)
        return self._new_handle("mutex", name), existed

    def create_event(self, name: str) -> int | None:
        self.events.setdefault(name, threading.Event())
        return self._new_handle("event", name)

    def open_event(self, name: str) -> int | None:
        if name not in self.events:
            return None
        return self._new_handle("event", name)

    def set_event(self, handle: int) -> None:
        self.events[self._handles[handle][1]].set()

    def wait(self, handle: int, timeout_ms: int) -> bool:
        event = self.events[self._handles[handle][1]]
        if not event.wait(timeout_ms / 1000):
            return False
        event.clear()
        return True

    def close(self, handle: int) -> None:
        self.closed.append(handle)


@pytest.fixture
def fake_win32(monkeypatch):
    fake = FakeWin32()
    monkeypatch.setattr(single_instance, "_win32", lambda: fake)
    return fake


def test_first_launch_gets_lock(fake_win32):
    lock = acquire_instance_lock()

    assert lock is not None
    assert single_instance.MUTEX_NAME in fake_win32.mutexes


def test_second_launch_is_rejected_and_handle_closed(fake_win32):
    first = acquire_instance_lock()
    assert first is not None

    second = acquire_instance_lock()

    assert second is None
    assert len(fake_win32.closed) == 1


def test_release_closes_handles_once(fake_win32):
    first = acquire_instance_lock()
    assert first is not None

    first.release()
    first.release()

    # 互斥锁和显示事件各关一次，重复释放不会重复关闭
    assert len(fake_win32.closed) == 2


def test_lock_creation_failure_does_not_block_startup(monkeypatch):
    class BrokenWin32(FakeWin32):
        def create_mutex(self, name: str) -> tuple[int | None, bool]:
            return None, False

    monkeypatch.setattr(single_instance, "_win32", lambda: BrokenWin32())

    assert isinstance(acquire_instance_lock(), InstanceLock)


def test_notify_without_running_instance_returns_false(fake_win32):
    assert notify_running_instance() is False


def test_notify_signals_running_instance(fake_win32):
    assert acquire_instance_lock() is not None

    assert notify_running_instance() is True
    assert fake_win32.events[single_instance.SHOW_EVENT_NAME].is_set()


def test_listener_calls_back_on_signal_and_stops(fake_win32):
    shown = threading.Event()
    listener = ShowRequestListener(shown.set)
    assert acquire_instance_lock() is not None
    listener.start()

    assert notify_running_instance() is True

    assert shown.wait(WAIT_S)
    listener.stop()


def test_signal_sent_before_listener_starts_is_not_lost(fake_win32):
    shown = threading.Event()
    assert acquire_instance_lock() is not None
    assert notify_running_instance() is True

    listener = ShowRequestListener(shown.set)
    listener.start()

    assert shown.wait(WAIT_S)
    listener.stop()


def test_listener_survives_callback_error(fake_win32):
    calls: list[int] = []
    first_called = threading.Event()
    shown = threading.Event()

    def on_show() -> None:
        calls.append(1)
        if len(calls) == 1:
            first_called.set()
            raise RuntimeError("boom")
        shown.set()

    listener = ShowRequestListener(on_show)
    assert acquire_instance_lock() is not None
    listener.start()

    # 事件是自动复位的，连发会合并，所以等第一次回调后再发第二次
    notify_running_instance()
    assert first_called.wait(WAIT_S)
    notify_running_instance()

    assert shown.wait(WAIT_S)
    listener.stop()


def test_listener_stop_without_start_is_safe(fake_win32):
    ShowRequestListener(lambda: None).stop()


def test_non_windows_platform_is_noop(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")

    lock = acquire_instance_lock()

    assert isinstance(lock, InstanceLock)
    lock.release()
    assert notify_running_instance() is False
    listener = ShowRequestListener(lambda: None)
    listener.start()
    listener.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="需要真实的 Windows 命名对象")
def test_real_windows_named_objects(monkeypatch):
    # 换成随机名字，避免和正在运行的真实 today-left 冲突
    suffix = uuid.uuid4().hex
    monkeypatch.setattr(single_instance, "MUTEX_NAME", f"Local\\today-left-test-{suffix}")
    monkeypatch.setattr(single_instance, "SHOW_EVENT_NAME", f"Local\\today-left-show-test-{suffix}")
    shown = threading.Event()

    first = acquire_instance_lock()
    assert first is not None
    try:
        assert acquire_instance_lock() is None
        listener = ShowRequestListener(shown.set)
        listener.start()
        assert notify_running_instance() is True
        assert shown.wait(WAIT_S)
        listener.stop()
    finally:
        first.release()


def test_no_window_skips_desktop_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"lock": 0, "run": 0}

    def fake_acquire() -> None:
        called["lock"] += 1
        return None

    def fake_run(_args: object) -> None:
        called["run"] += 1

    monkeypatch.setattr(sys, "argv", ["run.py", "--no-window"])
    monkeypatch.setattr(run, "_run", fake_run)
    monkeypatch.setattr(
        "app.core.single_instance.acquire_instance_lock",
        fake_acquire,
    )

    run.main()

    assert called["lock"] == 0
    assert called["run"] == 1


def test_second_desktop_launch_notifies_running_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = {"notify": 0, "run": 0}

    def fake_notify() -> bool:
        called["notify"] += 1
        return True

    def fake_run(_args: object) -> None:
        called["run"] += 1

    monkeypatch.setattr(sys, "argv", ["run.py"])
    monkeypatch.setattr(run, "_run", fake_run)
    monkeypatch.setattr(
        "app.core.single_instance.acquire_instance_lock",
        lambda: None,
    )
    monkeypatch.setattr(
        "app.core.single_instance.notify_running_instance",
        fake_notify,
    )

    run.main()

    assert called["notify"] == 1
    assert called["run"] == 0


def test_desktop_busy_without_listener_is_logged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logged: list[str] = []

    class FakeLogger:
        def error(self, message: str, *_args: object) -> None:
            logged.append(message)

    monkeypatch.setattr(sys, "argv", ["run.py"])
    monkeypatch.setattr(run, "_run", lambda _args: None)
    monkeypatch.setattr(
        "app.core.single_instance.acquire_instance_lock",
        lambda: None,
    )
    monkeypatch.setattr(
        "app.core.single_instance.notify_running_instance",
        lambda: False,
    )
    monkeypatch.setattr(
        "app.core.logging_setup.get_logger",
        lambda: FakeLogger(),
    )

    run.main()

    assert logged == ["desktop_instance_busy"]
