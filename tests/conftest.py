from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    from app.main import create_app

    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        test_client.headers.update({"X-Today-Left": "1"})
        yield test_client
