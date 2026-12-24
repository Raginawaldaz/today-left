"""数据目录解析：源码、打包、移动 exe 与环境变量覆盖。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.paths import data_dir, project_root, remember_file


@pytest.fixture
def isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("TODAY_LEFT_DATA", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localapp"))
    return tmp_path


def _write_remembered(path: Path) -> None:
    remember = remember_file()
    remember.parent.mkdir(parents=True, exist_ok=True)
    remember.write_text(str(path), encoding="utf-8")


def _make_frozen_exe(directory: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    exe = directory / "today-left.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    return exe


def _make_project_with_dist_exe(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "run.py").write_text("# fake\n", encoding="utf-8")
    (root / "app").mkdir()
    return _make_frozen_exe(root / "dist", monkeypatch)


def test_source_data_dir_is_project_data(isolated_paths: Path) -> None:
    result = data_dir()
    assert result == (project_root() / "data").resolve()


def test_env_override_wins(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    override = isolated_paths / "override-data"
    monkeypatch.setenv("TODAY_LEFT_DATA", str(override))
    result = data_dir()
    assert result == override.resolve()
    assert not remember_file().exists()


def test_frozen_exe_under_dist_uses_project_data(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = isolated_paths / "proj"
    _make_project_with_dist_exe(root, monkeypatch)
    expected = (root / "data").resolve()
    assert data_dir() == expected
    assert remember_file().read_text(encoding="utf-8") == str(expected)


def test_frozen_exe_moved_away_uses_remembered_data(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remembered = (isolated_paths / "remembered-data").resolve()
    remembered.mkdir()
    _write_remembered(remembered)
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    assert data_dir() == remembered


def test_frozen_without_project_or_remember_falls_back_beside_exe(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = isolated_paths / "alone"
    _make_frozen_exe(exe_dir, monkeypatch)
    assert data_dir() == (exe_dir / "data").resolve()


def test_source_run_writes_remember_file(isolated_paths: Path) -> None:
    expected = (project_root() / "data").resolve()
    data_dir()
    assert remember_file().read_text(encoding="utf-8") == str(expected)


@pytest.mark.parametrize(
    "kind",
    ["empty", "relative", "unusable"],
)
def test_invalid_remember_file_is_ignored(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    exe_dir = isolated_paths / "alone"
    _make_frozen_exe(exe_dir, monkeypatch)
    if kind == "empty":
        _write_remembered_raw("")
    elif kind == "relative":
        _write_remembered_raw("relative-data")
    else:
        blocker = isolated_paths / "not-a-dir"
        blocker.write_text("blocked", encoding="utf-8")
        _write_remembered_raw(str(blocker.resolve()))
    assert data_dir() == (exe_dir / "data").resolve()


def _write_remembered_raw(content: str) -> None:
    remember = remember_file()
    remember.parent.mkdir(parents=True, exist_ok=True)
    remember.write_text(content, encoding="utf-8")
