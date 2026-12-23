from __future__ import annotations


def test_settings_hide_api_key(client):
    empty = client.get("/api/settings")
    assert empty.status_code == 200
    body = empty.json()
    assert body["llm_configured"] is False
    assert "llm_api_key" not in body

    saved = client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo-model",
            "llm_supports_vision": True,
        },
    )
    assert saved.status_code == 200
    data = saved.json()
    assert data["llm_configured"] is True
    assert data["llm_key_set"] is True
    assert data["llm_supports_vision"] is True
    assert "secret-key" not in saved.text

    again = client.get("/api/settings").json()
    assert again["llm_model"] == "demo-model"
    assert "llm_api_key" not in again


def test_change_base_url_requires_key(client):
    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )
    changed = client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://other.test/v1",
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )
    assert changed.status_code == 400

    kept = client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_model": "demo-model-2",
            "llm_supports_vision": False,
        },
    )
    assert kept.status_code == 200
    assert kept.json()["llm_model"] == "demo-model-2"
    assert kept.json()["llm_key_set"] is True
