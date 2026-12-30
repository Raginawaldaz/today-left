from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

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


def _text_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(data)


@pytest.fixture
def pdf_factory() -> Callable[..., bytes]:
    def make_pdf(text: str | None = "Project plan", page_count: int = 1, password: str | None = None) -> bytes:
        if text is not None:
            assert page_count == 1 and password is None
            return _text_pdf(text)
        writer = PdfWriter()
        for _ in range(page_count):
            writer.add_blank_page(width=200, height=200)
        if password:
            writer.encrypt(password)
        output = BytesIO()
        writer.write(output)
        return output.getvalue()

    return make_pdf
