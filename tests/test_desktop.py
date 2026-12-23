from __future__ import annotations

from app.desktop import find_free_port
from app.paths import is_frozen, static_dir


def test_static_dir_exists():
    assert (static_dir() / "index.html").exists()
    assert is_frozen() is False


def test_find_free_port():
    port = find_free_port()
    assert 1024 <= port <= 65535
