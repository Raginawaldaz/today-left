"""桌面启动：每次都打开新窗口，不再拦截第二次启动。"""

from __future__ import annotations

import sys

import pytest

import run


def test_no_window_starts_server(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"run": 0}

    def fake_run(_args: object) -> None:
        called["run"] += 1

    monkeypatch.setattr(sys, "argv", ["run.py", "--no-window"])
    monkeypatch.setattr(run, "_run", fake_run)

    run.main()

    assert called["run"] == 1


def test_desktop_launch_starts_new_window(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"run": 0}

    def fake_run(_args: object) -> None:
        called["run"] += 1

    monkeypatch.setattr(sys, "argv", ["run.py"])
    monkeypatch.setattr(run, "_run", fake_run)

    run.main()
    run.main()

    assert called["run"] == 2
