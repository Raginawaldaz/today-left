"""外层运行日志：默认只记录脱敏后的错误，并按大小轮转。"""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler

from app.paths import log_path

LOG_MAX_BYTES = 1 * 1024 * 1024
LOG_BACKUP_COUNT = 1
LOGGER_NAME = "today_left"
_DEBUG = False
_CONFIGURED = False

_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_HOST_RE = re.compile(
    r"\b(?:localhost|(?:\d{1,3}\.){3}\d{1,3}|(?:[a-z0-9-]+\.)+[a-z]{2,})\b",
    re.IGNORECASE,
)
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|authorization|bearer|token|password)\s*[:=]\s*\S+"
)
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")


def is_debug() -> bool:
    return _DEBUG


def redact_text(text: str, *, debug: bool | None = None) -> str:
    """去掉日志中的密钥；非 debug 时同时去掉 URL 与主机名。"""
    redacted = _SECRET_RE.sub(r"\1=[redacted]", text)
    redacted = _SK_RE.sub("[redacted-key]", redacted)
    use_debug = _DEBUG if debug is None else debug
    if use_debug:
        return redacted
    redacted = _URL_RE.sub("[redacted-url]", redacted)
    redacted = _HOST_RE.sub("[redacted-host]", redacted)
    return redacted


class RedactingFormatter(logging.Formatter):
    """格式化日志并按当前 debug 开关脱敏。"""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def setup_logging(debug: bool | None = None) -> None:
    """配置轮转文件日志。默认只记录 ERROR 及以上。"""
    global _DEBUG, _CONFIGURED
    if debug is not None:
        _DEBUG = bool(debug)
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    level = logging.DEBUG if _DEBUG else logging.ERROR
    handler = RotatingFileHandler(
        log_path(),
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(
        RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    root.addHandler(handler)
    root.setLevel(level)
    logging.getLogger("uvicorn").setLevel(logging.DEBUG if _DEBUG else logging.WARNING)
    logging.getLogger("uvicorn.error").setLevel(
        logging.DEBUG if _DEBUG else logging.WARNING
    )
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    _CONFIGURED = True
    _install_excepthook()


def _install_excepthook() -> None:
    def _hook(exc_type, exc, traceback) -> None:
        logging.getLogger(LOGGER_NAME).error(
            "uncaught_exception type=%s",
            getattr(exc_type, "__name__", "Exception"),
            exc_info=(exc_type, exc, traceback),
        )

    sys.excepthook = _hook


def get_logger() -> logging.Logger:
    if not _CONFIGURED:
        setup_logging()
    return logging.getLogger(LOGGER_NAME)


def log_llm_failure(event: str, status: int | None = None) -> None:
    """向外层日志写入脱敏后的 LLM 失败事件。"""
    logger = get_logger()
    if status is None:
        logger.error("%s", event)
        return
    logger.error("%s status=%s", event, status)
