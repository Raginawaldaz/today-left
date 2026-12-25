"""自定义桌宠形象接口。"""

from __future__ import annotations

import pytest

from app.pet.bridge import activate_bridge_for_tests, clear_bridge_for_tests
from tests.test_pet_profile import png_bytes

PET_TOKEN = "pet-token-for-profile-tests"


@pytest.fixture(autouse=True)
def _reset_bridge():
    clear_bridge_for_tests()
    yield
    clear_bridge_for_tests()


def _pet_headers(token: str = PET_TOKEN) -> dict[str, str]:
    return {"X-Today-Left": "1", "X-Today-Left-Pet": token}


def test_pet_profile_requires_login(raw_client) -> None:
    assert raw_client.get("/api/desktop/pet-profile").status_code == 401
    assert raw_client.put("/api/desktop/pet-profile", json={"name": "团子"}).status_code == 401
    assert raw_client.delete("/api/desktop/pet-profile").status_code == 401
    uploaded = raw_client.put(
        "/api/desktop/pet-profile/images/idle",
        files={"image": ("idle.png", png_bytes(), "image/png")},
    )
    assert uploaded.status_code == 401


def test_pet_token_cannot_change_profile(client) -> None:
    activate_bridge_for_tests(8000, PET_TOKEN)
    client.cookies.clear()
    headers = _pet_headers()
    assert client.get("/api/desktop/pet-profile", headers=headers).status_code == 401
    assert client.put(
        "/api/desktop/pet-profile",
        headers=headers,
        json={"name": "团子"},
    ).status_code == 401
    uploaded = client.put(
        "/api/desktop/pet-profile/images/idle",
        headers=headers,
        files={"image": ("idle.png", png_bytes(), "image/png")},
    )
    assert uploaded.status_code == 401
    assert client.delete("/api/desktop/pet-profile", headers=headers).status_code == 401


def test_pet_profile_upload_read_and_reset(client) -> None:
    empty = client.get("/api/desktop/pet-profile")
    assert empty.status_code == 200
    assert empty.json()["name"] == "小羊"
    assert empty.json()["customized"] is False
    assert empty.json()["images"]["idle"] is None

    saved = client.put("/api/desktop/pet-profile", json={"name": "  团子  "})
    assert saved.status_code == 200
    assert saved.json()["name"] == "团子"
    assert saved.json()["customized"] is True

    uploaded = client.put(
        "/api/desktop/pet-profile/images/idle",
        files={"image": ("idle.png", png_bytes(), "image/png")},
    )
    assert uploaded.status_code == 200
    idle_url = uploaded.json()["images"]["idle"]
    assert idle_url is not None
    assert idle_url.startswith("data:image/png;base64,")
    assert uploaded.json()["images"]["happy"] is None

    reset = client.delete("/api/desktop/pet-profile")
    assert reset.status_code == 200
    assert reset.json()["name"] == "小羊"
    assert reset.json()["customized"] is False
    assert reset.json()["images"]["idle"] is None


def test_pet_profile_rejects_bad_image_and_unknown_state(client) -> None:
    bad = client.put(
        "/api/desktop/pet-profile/images/idle",
        files={"image": ("idle.png", b"not-png", "image/png")},
    )
    assert bad.status_code == 400
    assert "PNG" in bad.json()["detail"]

    unknown = client.put(
        "/api/desktop/pet-profile/images/sleep",
        files={"image": ("sleep.png", png_bytes(), "image/png")},
    )
    assert unknown.status_code == 422

    too_long = client.put("/api/desktop/pet-profile", json={"name": "一二三四五六七八九"})
    assert too_long.status_code == 400
