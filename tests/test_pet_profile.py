"""自定义桌宠名字、图片回退、校验和台词。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from app.pet.motion import SPRITE_DRAFT, SPRITE_HAPPY, SPRITE_IDLE, SPRITE_URGENT
from app.pet.profile import (
    DEFAULT_BACK,
    DEFAULT_NAME,
    DEFAULT_PETTED_LINES,
    DEFAULT_SPIN,
    DEFAULT_WAKE,
    DEFAULT_WELCOME,
    IMAGE_MAX_BYTES,
    IMAGE_SIZE,
    card_profile,
    custom_image_path,
    is_customized,
    load_name,
    pet_text,
    reset_profile,
    revision,
    save_image,
    save_name,
    sprite_path,
)


def png_bytes(width: int = IMAGE_SIZE, height: int = IMAGE_SIZE) -> bytes:
    """生成一张可校验尺寸的 RGBA PNG。"""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    pixel = b"\xff\x00\x00\xff"
    raw = b"".join(b"\x00" + pixel * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    return tmp_path


def test_default_profile_uses_builtin_sheep(data_dir: Path) -> None:
    assert load_name() == DEFAULT_NAME
    assert is_customized() is False
    assert sprite_path(SPRITE_IDLE).name == "sheep_idle.png"
    assert sprite_path(SPRITE_HAPPY).name == "sheep_happy.png"
    text = pet_text()
    assert text.welcome == DEFAULT_WELCOME
    assert text.back == DEFAULT_BACK
    assert text.spin == DEFAULT_SPIN
    assert text.wake == DEFAULT_WAKE
    assert text.petted_lines == DEFAULT_PETTED_LINES
    assert text.hide_label == "隐藏桌宠"
    assert text.show_label == "显示桌宠"
    assert custom_image_path("idle") is None


def test_idle_image_fills_missing_states(data_dir: Path) -> None:
    save_image("idle", png_bytes())
    idle = custom_image_path("idle")
    assert idle is not None
    assert sprite_path(SPRITE_IDLE) == idle
    assert sprite_path(SPRITE_HAPPY) == idle
    assert sprite_path(SPRITE_URGENT) == idle
    assert sprite_path(SPRITE_DRAFT) == idle
    assert is_customized() is True


def test_happy_image_only_replaces_happy_state(data_dir: Path) -> None:
    save_image("idle", png_bytes())
    save_image("happy", png_bytes())
    idle = custom_image_path("idle")
    happy = custom_image_path("happy")
    assert sprite_path(SPRITE_HAPPY) == happy
    assert sprite_path(SPRITE_IDLE) == idle
    assert sprite_path(SPRITE_URGENT) == idle
    assert sprite_path(SPRITE_DRAFT) == idle


def test_state_image_requires_idle(data_dir: Path) -> None:
    with pytest.raises(ValueError, match="请先上传待机图"):
        save_image("happy", png_bytes())
    assert custom_image_path("happy") is None


def test_rejects_invalid_images(data_dir: Path) -> None:
    with pytest.raises(ValueError, match="PNG"):
        save_image("idle", b"not-a-png")
    with pytest.raises(ValueError, match="360x360"):
        save_image("idle", png_bytes(10, 10))
    too_big = png_bytes() + b"\x00" * (IMAGE_MAX_BYTES + 1)
    with pytest.raises(ValueError, match="1MB"):
        save_image("idle", too_big)
    with pytest.raises(ValueError, match="为空"):
        save_image("idle", b"")
    assert custom_image_path("idle") is None


def test_name_rules_and_custom_lines(data_dir: Path) -> None:
    save_name("  团子  ")
    assert load_name() == "团子"
    assert is_customized() is True
    text = pet_text()
    assert text.welcome == "团子来啦!"
    assert text.back == "我回来啦!"
    assert text.spin == "转圈圈~"
    assert text.wake == "欸?! 我没睡着!"
    assert text.petted_lines[0] == "嘿嘿~ 摸头好舒服!"
    assert text.hide_label == "隐藏桌宠"
    assert text.show_label == "显示桌宠"
    save_name("   ")
    assert load_name() == DEFAULT_NAME
    assert is_customized() is False
    with pytest.raises(ValueError, match="最长"):
        save_name("一二三四五六七八九")


def test_broken_profile_json_falls_back_to_default_name(data_dir: Path) -> None:
    folder = data_dir / "pet_custom"
    folder.mkdir()
    (folder / "profile.json").write_text("{not-json", encoding="utf-8")
    assert load_name() == DEFAULT_NAME


def test_reset_restores_default_and_bumps_revision(data_dir: Path) -> None:
    before = revision()
    save_name("团子")
    save_image("idle", png_bytes())
    assert revision() > before
    reset_profile()
    assert load_name() == DEFAULT_NAME
    assert custom_image_path("idle") is None
    assert is_customized() is False
    assert sprite_path(SPRITE_IDLE).name == "sheep_idle.png"
    assert revision() > before + 1


def test_card_profile_omits_image_when_revision_unchanged(data_dir: Path) -> None:
    current = revision()
    assert card_profile(current) == {"revision": current}
    save_name("团子")
    payload = card_profile(current)
    assert payload["name"] == "团子"
    assert payload["avatar"] is None
    save_image("idle", png_bytes())
    updated = card_profile(int(payload["revision"]))
    assert updated["avatar"] is not None
    assert str(updated["avatar"]).startswith("data:image/png;base64,")
