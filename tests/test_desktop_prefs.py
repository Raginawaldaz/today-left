"""桌宠开关偏好接口。"""

from __future__ import annotations

from app.paths import pet_state_path


def test_desktop_prefs_require_login(raw_client) -> None:
    assert raw_client.get("/api/desktop/prefs").status_code == 401
    assert raw_client.put("/api/desktop/prefs", json={"pet_enabled": False}).status_code == 401


def test_desktop_prefs_default_enabled(client) -> None:
    response = client.get("/api/desktop/prefs")
    assert response.status_code == 200
    assert response.json() == {"pet_enabled": True}


def test_desktop_prefs_can_disable_pet(client) -> None:
    saved = client.put("/api/desktop/prefs", json={"pet_enabled": False})
    assert saved.status_code == 200
    assert saved.json() == {"pet_enabled": False}
    again = client.get("/api/desktop/prefs")
    assert again.json() == {"pet_enabled": False}
    raw = pet_state_path().read_text(encoding="utf-8")
    assert '"enabled": false' in raw
