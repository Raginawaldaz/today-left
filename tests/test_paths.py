"""数据目录解析：源码、打包、盘符扫描与环境变量覆盖。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.core.paths import (
    _drive_letter,
    _find_existing_today_left_root,
    _list_fixed_drive_roots,
    _ordered_drive_roots,
    data_dir,
    project_root,
    remember_file,
)


@pytest.fixture
def isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("TODAY_LEFT_DATA", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localapp"))
    fake_drives = _fake_drives(tmp_path, ["C", "D"])
    monkeypatch.setattr(
        "app.core.paths._list_fixed_drive_roots",
        lambda: list(fake_drives),
    )
    return tmp_path


def _fake_drives(tmp_path: Path, letters: list[str]) -> list[Path]:
    roots: list[Path] = []
    for letter in letters:
        root = tmp_path / "drives" / letter
        root.mkdir(parents=True, exist_ok=True)
        roots.append(root)
    return roots


def _drive_root(tmp_path: Path, letter: str) -> Path:
    return (tmp_path / "drives" / letter).resolve()


def _use_drive_letters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, letters: list[str]
) -> list[Path]:
    roots = _fake_drives(tmp_path, letters)
    monkeypatch.setattr("app.core.paths._list_fixed_drive_roots", lambda: list(roots))
    return roots


def _write_remembered(path: Path) -> None:
    remember = remember_file()
    remember.parent.mkdir(parents=True, exist_ok=True)
    remember.write_text(str(path), encoding="utf-8")


def _write_remembered_raw(content: str) -> None:
    remember = remember_file()
    remember.parent.mkdir(parents=True, exist_ok=True)
    remember.write_text(content, encoding="utf-8")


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


def test_frozen_scan_beats_project_dist(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive_d = _drive_root(isolated_paths, "D")
    existing = drive_d / "today-left"
    (existing / "data").mkdir(parents=True)
    root = isolated_paths / "proj"
    _make_project_with_dist_exe(root, monkeypatch)
    expected = (existing / "data").resolve()
    assert data_dir() == expected
    assert remember_file().read_text(encoding="utf-8") == str(expected)
    assert not (root / "data").exists()


def test_frozen_reuses_existing_today_left_data(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive_d = _drive_root(isolated_paths, "D")
    data_path = drive_d / "today-left" / "data"
    data_path.mkdir(parents=True)
    marker = data_path / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    assert data_dir() == data_path.resolve()
    assert marker.read_text(encoding="utf-8") == "keep"


def test_frozen_creates_data_under_existing_today_left(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive_d = _drive_root(isolated_paths, "D")
    project_dir = drive_d / "today-left"
    project_dir.mkdir()
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    expected = (project_dir / "data").resolve()
    assert data_dir() == expected
    assert expected.is_dir()
    assert list((isolated_paths / "drives").rglob("today-left")) == [project_dir]


def test_frozen_creates_today_left_on_d_when_missing(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    expected = (_drive_root(isolated_paths, "D") / "today-left" / "data").resolve()
    assert data_dir() == expected
    assert expected.is_dir()
    assert not (_drive_root(isolated_paths, "C") / "today-left").exists()


def test_frozen_creates_on_c_when_only_c_drive(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_drive_letters(isolated_paths, monkeypatch, ["C"])
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    expected = (_drive_root(isolated_paths, "C") / "today-left" / "data").resolve()
    assert data_dir() == expected
    assert expected.is_dir()


def test_frozen_prefers_d_when_c_and_d_both_exist(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive_c = _drive_root(isolated_paths, "C")
    drive_d = _drive_root(isolated_paths, "D")
    (drive_c / "today-left" / "data").mkdir(parents=True)
    (drive_d / "today-left" / "data").mkdir(parents=True)
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    assert data_dir() == (drive_d / "today-left" / "data").resolve()


def test_frozen_skips_today_left_file_and_uses_next_drive(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_drive_letters(isolated_paths, monkeypatch, ["C", "D", "E"])
    drive_d = _drive_root(isolated_paths, "D")
    (drive_d / "today-left").write_text("blocked", encoding="utf-8")
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    expected = (_drive_root(isolated_paths, "E") / "today-left" / "data").resolve()
    assert data_dir() == expected
    assert (drive_d / "today-left").is_file()


def test_frozen_reuses_dir_that_appears_before_create(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive_d = _drive_root(isolated_paths, "D")
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    calls = {"count": 0}

    def find_after_first_miss() -> Path | None:
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        appeared = drive_d / "today-left"
        appeared.mkdir(exist_ok=True)
        return _find_existing_today_left_root()

    monkeypatch.setattr(
        "app.core.paths._find_existing_today_left_root", find_after_first_miss
    )
    expected = (drive_d / "today-left" / "data").resolve()
    assert data_dir() == expected
    assert list((isolated_paths / "drives").rglob("today-left")) == [
        drive_d / "today-left"
    ]


def test_frozen_second_start_does_not_create_again(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    first = data_dir()
    second = data_dir()
    assert first == second
    created = list((isolated_paths / "drives").rglob("today-left"))
    assert created == [_drive_root(isolated_paths, "D") / "today-left"]


def test_frozen_scan_does_not_need_to_read_today_left_files(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive_d = _drive_root(isolated_paths, "D")
    project_dir = drive_d / "today-left"
    data_path = project_dir / "data"
    data_path.mkdir(parents=True)
    sentinel = project_dir / "do-not-read.bin"
    sentinel.write_bytes(b"secret")
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    assert data_dir() == data_path.resolve()
    assert sentinel.read_bytes() == b"secret"


def test_frozen_scan_beats_remembered_data(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remembered = (isolated_paths / "remembered-data").resolve()
    remembered.mkdir()
    _write_remembered(remembered)
    drive_d = _drive_root(isolated_paths, "D")
    expected_root = drive_d / "today-left" / "data"
    expected_root.mkdir(parents=True)
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    assert data_dir() == expected_root.resolve()


def test_frozen_exe_under_dist_uses_project_data_when_no_drives(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.paths._list_fixed_drive_roots", lambda: [])
    root = isolated_paths / "proj"
    _make_project_with_dist_exe(root, monkeypatch)
    expected = (root / "data").resolve()
    assert data_dir() == expected
    assert remember_file().read_text(encoding="utf-8") == str(expected)


def test_frozen_exe_moved_away_uses_remembered_data(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.paths._list_fixed_drive_roots", lambda: [])
    remembered = (isolated_paths / "remembered-data").resolve()
    remembered.mkdir()
    _write_remembered(remembered)
    _make_frozen_exe(isolated_paths / "desktop", monkeypatch)
    assert data_dir() == remembered


def test_frozen_without_project_or_remember_falls_back_beside_exe(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.paths._list_fixed_drive_roots", lambda: [])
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
def test_invalid_remember_file_creates_on_scan_drive(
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
    expected = (_drive_root(isolated_paths, "D") / "today-left" / "data").resolve()
    assert data_dir() == expected


@pytest.mark.parametrize(
    "kind",
    ["empty", "relative", "unusable"],
)
def test_invalid_remember_file_is_ignored_without_drives(
    isolated_paths: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr("app.core.paths._list_fixed_drive_roots", lambda: [])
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


def test_ordered_drive_roots_puts_d_first_and_c_last(tmp_path: Path) -> None:
    roots = _fake_drives(tmp_path, ["C", "E", "D", "A"])
    ordered = _ordered_drive_roots(roots)
    assert [_drive_letter(root) for root in ordered] == ["D", "E", "A", "C"]


def test_list_fixed_drive_roots_does_not_raise() -> None:
    roots = _list_fixed_drive_roots()
    assert isinstance(roots, list)
    for root in roots:
        assert _drive_letter(root)
