"""桌宠本机接口与专用令牌。"""

from __future__ import annotations

from datetime import date

import pytest

from app.pet_bridge import (
    PET_TOKEN_HEADER,
    activate_bridge_for_tests,
    clear_bridge_for_tests,
)

PET_TOKEN = "pet-token-for-tests"


@pytest.fixture(autouse=True)
def _reset_bridge():
    clear_bridge_for_tests()
    yield
    clear_bridge_for_tests()


def _pet_headers(token: str = PET_TOKEN) -> dict[str, str]:
    return {"X-Today-Left": "1", "X-Today-Left-Pet": token}


def test_pet_token_reads_board_after_login(client) -> None:
    activate_bridge_for_tests(8000, PET_TOKEN)
    client.post("/api/tasks", json={"title": "给小羊看", "due_date": date.today().isoformat()})
    client.cookies.clear()
    response = client.get("/api/pet/board", headers=_pet_headers())
    assert response.status_code == 200
    body = response.json()
    assert body["logged_in"] is True
    assert body["drafts"] == []
    assert [item["title"] for item in body["due_today"]] == ["给小羊看"]


def test_pet_token_cannot_open_other_apis(client) -> None:
    activate_bridge_for_tests(8000, PET_TOKEN)
    client.cookies.clear()
    today = client.get("/api/today", headers=_pet_headers())
    settings = client.get("/api/settings", headers=_pet_headers())
    assert today.status_code == 401
    assert settings.status_code == 401
    assert "给小羊看" not in today.text


def test_wrong_pet_token_rejected(client) -> None:
    activate_bridge_for_tests(8000, PET_TOKEN)
    client.cookies.clear()
    response = client.get("/api/pet/board", headers=_pet_headers("wrong-token"))
    assert response.status_code == 401
    assert "due_today" not in response.json()


def test_pet_board_requires_login_even_with_token(raw_client) -> None:
    activate_bridge_for_tests(8000, PET_TOKEN)
    response = raw_client.get("/api/pet/board", headers=_pet_headers())
    assert response.status_code == 401
    assert response.json()["detail"] == "请先登录"
    assert "overdue" not in response.json()


def test_pet_add_and_done_with_token(client) -> None:
    activate_bridge_for_tests(8000, PET_TOKEN)
    client.cookies.clear()
    created = client.post(
        "/api/pet/add",
        headers=_pet_headers(),
        json={"title": "桌宠记下"},
    )
    assert created.status_code == 200
    task_id = created.json()["id"]
    done = client.post(
        "/api/pet/done",
        headers=_pet_headers(),
        json={"id": task_id, "done": True},
    )
    assert done.status_code == 200
    assert done.json()["status"] == "done"


def test_pet_header_name_constant() -> None:
    assert PET_TOKEN_HEADER == "x-today-left-pet"
