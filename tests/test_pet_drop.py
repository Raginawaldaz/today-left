"""拖到小羊身上的文字和文件整理。"""

from __future__ import annotations

import base64

from app.pet.drop import (
    IMAGE_MAX_BYTES,
    IMAGE_MAX_COUNT,
    NOTE_EMPTY,
    NOTE_IMAGE_TOO_LARGE,
    NOTE_TEXT_TRUNCATED,
    NOTE_TOO_MANY_IMAGES,
    NOTE_UNSUPPORTED,
    TEXT_MAX_CHARS,
    build_drop_payload,
)
from tests.test_pet_profile import png_bytes


def test_plain_text_is_used_directly() -> None:
    payload = build_drop_payload("  明天交周报  ", [])
    assert payload.text == "明天交周报"
    assert payload.images == []
    assert payload.notes == []
    assert payload.usable is True


def test_text_files_read_utf8_and_gb18030(tmp_path) -> None:
    utf8_file = tmp_path / "utf8.txt"
    utf8_file.write_text("UTF 内容", encoding="utf-8")
    gbk_file = tmp_path / "gbk.md"
    gbk_file.write_bytes("国标内容".encode("gb18030"))
    payload = build_drop_payload("", [str(utf8_file), str(gbk_file)])
    assert payload.text == "UTF 内容\n\n国标内容"
    assert payload.notes == []


def test_files_take_priority_over_text(tmp_path) -> None:
    note = tmp_path / "note.txt"
    note.write_text("文件里的字", encoding="utf-8")
    payload = build_drop_payload("拖进来的字", [str(note)])
    assert payload.text == "文件里的字"


def test_long_text_is_truncated_with_note() -> None:
    payload = build_drop_payload("字" * (TEXT_MAX_CHARS + 5), [])
    assert len(payload.text) == TEXT_MAX_CHARS
    assert NOTE_TEXT_TRUNCATED in payload.notes


def test_images_are_encoded_with_mime(tmp_path) -> None:
    shot = tmp_path / "shot.PNG"
    shot.write_bytes(png_bytes(4, 4))
    payload = build_drop_payload("", [str(shot)])
    assert len(payload.images) == 1
    image = payload.images[0]
    assert image["name"] == "shot.PNG"
    assert image["mime"] == "image/png"
    assert base64.b64decode(image["data"]) == png_bytes(4, 4)


def test_too_many_and_too_large_images_are_skipped(tmp_path) -> None:
    paths = []
    for index in range(IMAGE_MAX_COUNT + 1):
        shot = tmp_path / f"shot{index}.png"
        shot.write_bytes(png_bytes(2, 2))
        paths.append(str(shot))
    payload = build_drop_payload("", paths)
    assert len(payload.images) == IMAGE_MAX_COUNT
    assert NOTE_TOO_MANY_IMAGES in payload.notes

    big = tmp_path / "big.jpg"
    big.write_bytes(b"\xff" * (IMAGE_MAX_BYTES + 1))
    large = build_drop_payload("", [str(big)])
    assert large.images == []
    assert NOTE_IMAGE_TOO_LARGE in large.notes
    assert large.usable is False


def test_folders_unknown_types_and_missing_paths(tmp_path) -> None:
    folder = tmp_path / "dir.txt"
    folder.mkdir()
    other = tmp_path / "data.csv"
    other.write_text("a,b", encoding="utf-8")
    missing = tmp_path / "missing.txt"
    payload = build_drop_payload("", [str(folder), str(other), str(missing)])
    assert payload.usable is False
    assert payload.notes == [NOTE_UNSUPPORTED, NOTE_EMPTY]


def test_payload_dict_is_serializable(tmp_path) -> None:
    shot = tmp_path / "a.webp"
    shot.write_bytes(b"RIFF")
    data = build_drop_payload("", [str(shot)]).to_dict()
    assert set(data) == {"text", "images", "notes"}
    assert data["images"][0]["mime"] == "image/webp"
