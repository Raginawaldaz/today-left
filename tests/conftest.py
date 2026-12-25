from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient

# 收集用例时可能先导入 app.core.main，避免碰到项目里的真实 data/
os.environ.setdefault(
    "TODAY_LEFT_DATA",
    tempfile.mkdtemp(prefix="today-left-test-"),
)

TEST_USERNAME = "tester"
TEST_PASSWORD = "password1"


@pytest.fixture
def raw_client(tmp_path, monkeypatch):
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    from app.core.main import create_app

    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        test_client.headers.update({"X-Today-Left": "1"})
        yield test_client


@pytest.fixture
def client(raw_client):
    registered = raw_client.post(
        "/api/auth/register",
        json={
            "username": TEST_USERNAME,
            "password": TEST_PASSWORD,
            "password_confirm": TEST_PASSWORD,
        },
    )
    assert registered.status_code == 200
    yield raw_client
