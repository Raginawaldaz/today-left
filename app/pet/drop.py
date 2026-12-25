"""整理拖到小羊身上的文字和文件，供智能录入预填。"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path

TEXT_MAX_CHARS = 20000
IMAGE_MAX_BYTES = 10 * 1024 * 1024
IMAGE_MAX_COUNT = 4
TEXT_SUFFIXES = frozenset({".txt", ".md"})
IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
TEXT_ENCODINGS = ("utf-8-sig", "gb18030")
NOTE_UNSUPPORTED = "只接收文字、txt、md 和 PNG / JPG / WebP 图片"
NOTE_TOO_MANY_IMAGES = f"一次最多 {IMAGE_MAX_COUNT} 张图片"
NOTE_IMAGE_TOO_LARGE = "单张图片不能超过 10MB"
NOTE_TEXT_TRUNCATED = f"文字超过 {TEXT_MAX_CHARS} 字，已截取前面部分"
NOTE_READ_FAILED = "有文件读不出来，已跳过"
NOTE_EMPTY = "没有可用的文字或图片"


@dataclass
class DropPayload:
    """拖入内容整理后的结果：文字、图片和给用户看的提示。"""

    text: str = ""
    images: list[dict[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        """是否有可以交给智能录入的内容。"""
        return bool(self.text.strip() or self.images)

    def to_dict(self) -> dict[str, object]:
        """转成可序列化给页面的字典。"""
        return {"text": self.text, "images": list(self.images), "notes": list(self.notes)}


def _add_note(payload: DropPayload, note: str) -> None:
    if note not in payload.notes:
        payload.notes.append(note)


def _read_text_file(path: Path) -> str | None:
    """按 UTF-8 读取文本，失败再按 GB18030；都失败返回 None。"""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    for encoding in TEXT_ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _read_image(path: Path, payload: DropPayload) -> None:
    if len(payload.images) >= IMAGE_MAX_COUNT:
        _add_note(payload, NOTE_TOO_MANY_IMAGES)
        return
    try:
        if path.stat().st_size > IMAGE_MAX_BYTES:
            _add_note(payload, NOTE_IMAGE_TOO_LARGE)
            return
        data = path.read_bytes()
    except OSError:
        _add_note(payload, NOTE_READ_FAILED)
        return
    payload.images.append(
        {
            "name": path.name,
            "mime": IMAGE_MIME_BY_SUFFIX[path.suffix.lower()],
            "data": base64.b64encode(data).decode("ascii"),
        }
    )


def _collect_file(raw_path: str, payload: DropPayload, texts: list[str]) -> None:
    path = Path(str(raw_path))
    suffix = path.suffix.lower()
    if not path.is_file():
        _add_note(payload, NOTE_UNSUPPORTED)
        return
    if suffix in IMAGE_MIME_BY_SUFFIX:
        _read_image(path, payload)
        return
    if suffix in TEXT_SUFFIXES:
        content = _read_text_file(path)
        if content is None:
            _add_note(payload, NOTE_READ_FAILED)
            return
        texts.append(content.strip())
        return
    _add_note(payload, NOTE_UNSUPPORTED)


def build_drop_payload(text: str, paths: list[str]) -> DropPayload:
    """把拖入的文字或文件整理成智能录入可用的内容。

    Args:
        text: 拖入的纯文字；有文件时忽略。
        paths: 拖入的文件路径列表。

    Returns:
        整理结果；不支持的内容只记入提示，不抛异常。
    """
    payload = DropPayload()
    texts: list[str] = []
    if paths:
        for raw_path in paths:
            _collect_file(raw_path, payload, texts)
    elif str(text or "").strip():
        texts.append(str(text).strip())
    joined = "\n\n".join(part for part in texts if part)
    if len(joined) > TEXT_MAX_CHARS:
        joined = joined[:TEXT_MAX_CHARS]
        _add_note(payload, NOTE_TEXT_TRUNCATED)
    payload.text = joined
    if not payload.usable:
        _add_note(payload, NOTE_EMPTY)
    return payload
