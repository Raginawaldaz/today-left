"""从本机文档里提取纯文字摘录：txt、md、csv、docx、xlsx、pptx。只用标准库。"""

from __future__ import annotations

import codecs
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from app.core.logging_setup import get_logger

TEXT_SUFFIXES = frozenset({".txt", ".md", ".csv"})
ZIP_SUFFIXES = frozenset({".docx", ".xlsx", ".pptx"})
READABLE_SUFFIXES = TEXT_SUFFIXES | ZIP_SUFFIXES
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PART_BYTES = 8 * 1024 * 1024
PER_FILE_CHARS = 3000
TOTAL_CHARS = 12000
XLSX_MAX_SHEETS = 5
XLSX_MAX_ROWS = 200
TRUNCATED_MARK = "…（内容已截断）"
TEXT_ENCODINGS = ("utf-8-sig", "gb18030")
UNSAFE_XML_MARKS = (b"<!DOCTYPE", b"<!ENTITY")
NUMBER_RE = re.compile(r"(\d+)")


def is_readable(name: str) -> bool:
    """文件类型是否支持提取文字。"""
    return Path(str(name)).suffix.casefold() in READABLE_SUFFIXES


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _natural_key(text: str) -> list[object]:
    return [int(part) if part.isdigit() else part for part in NUMBER_RE.split(text)]


def _parse_xml(data: bytes) -> ElementTree.Element | None:
    upper = data[:4096].upper()
    if any(mark in upper for mark in UNSAFE_XML_MARKS):
        return None
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return None


def _read_part(archive: zipfile.ZipFile, name: str) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return b""
    if info.file_size > MAX_PART_BYTES:
        return b""
    with archive.open(info) as handle:
        data = handle.read(MAX_PART_BYTES + 1)
    return b"" if len(data) > MAX_PART_BYTES else data


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    pieces: list[str] = []
    for node in paragraph.iter():
        name = _local(node.tag)
        if name == "t" and node.text:
            pieces.append(node.text)
        elif name == "tab":
            pieces.append("\t")
    return "".join(pieces).strip()


def _paragraphs(data: bytes) -> list[str]:
    root = _parse_xml(data)
    if root is None:
        return []
    lines = [_paragraph_text(node) for node in root.iter() if _local(node.tag) == "p"]
    return [line for line in lines if line]


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    root = _parse_xml(_read_part(archive, "xl/sharedStrings.xml"))
    if root is None:
        return []
    items: list[str] = []
    for node in root:
        if _local(node.tag) != "si":
            continue
        items.append("".join(t.text or "" for t in node.iter() if _local(t.tag) == "t"))
    return items


def _cell_text(cell: ElementTree.Element, shared: list[str]) -> str:
    kind = cell.get("t", "")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in cell.iter() if _local(t.tag) == "t").strip()
    value = next((child.text or "" for child in cell if _local(child.tag) == "v"), "")
    if kind == "s":
        try:
            return shared[int(value)].strip()
        except (ValueError, IndexError):
            return ""
    return value.strip()


def _sheet_lines(data: bytes, shared: list[str]) -> list[str]:
    root = _parse_xml(data)
    if root is None:
        return []
    lines: list[str] = []
    for row in root.iter():
        if _local(row.tag) != "row":
            continue
        cells = [_cell_text(cell, shared) for cell in row if _local(cell.tag) == "c"]
        text = "\t".join(item for item in cells if item)
        if text:
            lines.append(text)
        if len(lines) >= XLSX_MAX_ROWS:
            break
    return lines


def _zip_names(archive: zipfile.ZipFile, prefix: str) -> list[str]:
    names = [
        item
        for item in archive.namelist()
        if item.startswith(prefix) and item.endswith(".xml")
    ]
    return sorted(names, key=_natural_key)


def _docx_lines(archive: zipfile.ZipFile) -> list[str]:
    return _paragraphs(_read_part(archive, "word/document.xml"))


def _xlsx_lines(archive: zipfile.ZipFile) -> list[str]:
    shared = _shared_strings(archive)
    lines: list[str] = []
    sheets = _zip_names(archive, "xl/worksheets/sheet")[:XLSX_MAX_SHEETS]
    for index, name in enumerate(sheets, start=1):
        rows = _sheet_lines(_read_part(archive, name), shared)
        if rows:
            lines.append(f"[工作表 {index}]")
            lines.extend(rows)
    return lines


def _pptx_lines(archive: zipfile.ZipFile) -> list[str]:
    lines: list[str] = []
    for index, name in enumerate(_zip_names(archive, "ppt/slides/slide"), start=1):
        paragraphs = _paragraphs(_read_part(archive, name))
        if paragraphs:
            lines.append(f"[幻灯片 {index}]")
            lines.extend(paragraphs)
    return lines


def _plain_text(path: Path) -> str:
    with path.open("rb") as handle:
        data = handle.read(PER_FILE_CHARS * 4)
    for encoding in TEXT_ENCODINGS:
        # 增量解码允许读取上限处恰好截断一个多字节字符
        decoder = codecs.getincrementaldecoder(encoding)()
        try:
            return decoder.decode(data, final=False)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _office_text(path: Path, suffix: str) -> str:
    readers = {".docx": _docx_lines, ".xlsx": _xlsx_lines, ".pptx": _pptx_lines}
    with zipfile.ZipFile(path) as archive:
        return "\n".join(readers[suffix](archive))


def _clip(text: str, limit: int) -> str:
    clean = text.strip()
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip() + TRUNCATED_MARK


def extract_text(path: str, limit: int = PER_FILE_CHARS) -> str:
    """返回文件的文字摘录；类型不支持、文件太大或读取失败时返回空字符串。"""
    target = Path(path)
    suffix = target.suffix.casefold()
    if suffix not in READABLE_SUFFIXES or limit <= 0:
        return ""
    try:
        if not target.is_file() or target.stat().st_size > MAX_FILE_BYTES:
            return ""
        raw = _plain_text(target) if suffix in TEXT_SUFFIXES else _office_text(target, suffix)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        get_logger().error("doc_text_failed")
        return ""
    return _clip(raw, limit)


class ContentBudget:
    """控制一份周报里所有文件摘录的总字数。"""

    def __init__(self, total: int = TOTAL_CHARS, per_file: int = PER_FILE_CHARS) -> None:
        self.remaining = total
        self.per_file = per_file
        self.truncated = False

    def read(self, path: str) -> str:
        """按剩余额度读取一个文件的摘录。"""
        if self.remaining <= 0:
            self.truncated = True
            return ""
        text = extract_text(path, min(self.per_file, self.remaining))
        self.remaining -= len(text)
        if text.endswith(TRUNCATED_MARK):
            self.truncated = True
        return text
