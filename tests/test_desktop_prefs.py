"""桌宠开关偏好接口。"""

from __future__ import annotations

from app.core.paths import pet_state_path


def test_desktop_prefs_require_login(raw_client) -> None:
    assert raw_client.get("/api/desktop/prefs").status_code == 401
    assert raw_client.put("/api/desktop/prefs", json={"pet_enabled": False}).status_code == 401


def test_desktop_prefs_default_enabled(client) -> None:
    response = client.get("/api/desktop/prefs")
    assert response.status_code == 200
    assert response.json() == {"pet_enabled": True, "pet_size": 84}


def test_desktop_prefs_can_disable_pet(client) -> None:
    saved = client.put("/api/desktop/prefs", json={"pet_enabled": False})
    assert saved.status_code == 200
    assert saved.json() == {"pet_enabled": False, "pet_size": 84}
    again = client.get("/api/desktop/prefs")
    assert again.json() == {"pet_enabled": False, "pet_size": 84}
    raw = pet_state_path().read_text(encoding="utf-8")
    assert '"enabled": false' in raw


def test_desktop_prefs_can_change_size(client) -> None:
    saved = client.put("/api/desktop/prefs", json={"pet_size": 96})
    assert saved.status_code == 200
    assert saved.json() == {"pet_enabled": True, "pet_size": 96}
    again = client.get("/api/desktop/prefs")
    assert again.json() == {"pet_enabled": True, "pet_size": 96}
    toggle = client.put("/api/desktop/prefs", json={"pet_enabled": False})
    assert toggle.json() == {"pet_enabled": False, "pet_size": 96}
    raw = pet_state_path().read_text(encoding="utf-8")
    assert '"size": 96' in raw


def test_desktop_prefs_rejects_out_of_range_size(client) -> None:
    too_small = client.put("/api/desktop/prefs", json={"pet_size": 40})
    too_big = client.put("/api/desktop/prefs", json={"pet_size": 200})
    empty = client.put("/api/desktop/prefs", json={})
    assert too_small.status_code == 422
    assert too_big.status_code == 422
    assert empty.status_code == 422
    assert client.get("/api/desktop/prefs").json()["pet_size"] == 84
