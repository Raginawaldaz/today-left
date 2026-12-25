"""外层运行日志：默认只记录脱敏后的错误，并按大小轮转。"""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler

from app.core.paths import log_path

LOG_MAX_BYTES = 1 * 1024 * 1024
LOG_BACKUP_COUNT = 1
LOGGER_NAME = "today_left"
APP_DIR_LABEL = "app"
HOST_TLD_MIN_LEN = 2
HOST_TLD_MAX_LEN = 24
HOST_MULTI_LABEL_MIN = 3
_DEBUG = False
_CONFIGURED = False
_CONFIGURED_PATH: str | None = None

_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_HOST_RE = re.compile(
    r"\b(?:localhost|(?:\d{1,3}\.){3}\d{1,3}|(?:[a-z0-9-]+\.)+[a-z]{2,})\b",
    re.IGNORECASE,
)
_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|authorization|bearer|token|password)\s*[:=]\s*\S+"
)
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")
_CODE_SUFFIXES = frozenset(
    {
        "py",
        "pyc",
        "pyo",
        "pyw",
        "pyd",
        "js",
        "mjs",
        "cjs",
        "ts",
        "tsx",
        "jsx",
        "json",
        "md",
        "txt",
        "html",
        "htm",
        "css",
        "xml",
        "yml",
        "yaml",
        "toml",
        "ini",
        "cfg",
        "log",
        "db",
        "sqlite",
        "bin",
        "exe",
        "dll",
        "so",
    }
)
_HOST_TLDS = frozenset(
    {
        "com",
        "net",
        "org",
        "edu",
        "gov",
        "mil",
        "int",
        "info",
        "biz",
        "name",
        "pro",
        "io",
        "ai",
        "app",
        "dev",
        "cloud",
        "xyz",
        "top",
        "site",
        "online",
        "tech",
        "co",
        "cn",
        "uk",
        "jp",
        "de",
        "fr",
        "ru",
        "us",
        "hk",
        "tw",
        "kr",
        "au",
        "ca",
        "test",
        "local",
        "lan",
        "localhost",
        "invalid",
        "example",
    }
)


def is_debug() -> bool:
    return _DEBUG


def _looks_like_host(token: str) -> bool:
    """判断候选片段是否应按主机名脱敏。"""
    if token.casefold() == "localhost":
        return True
    if _IPV4_RE.fullmatch(token):
        return True
    labels = token.split(".")
    if len(labels) < 2:
        return False
    if any(any(char.isupper() for char in label) for label in labels):
        return False
    suffix = labels[-1].lower()
    if suffix in _CODE_SUFFIXES:
        return False
    if not suffix.isalpha():
        return False
    if not (HOST_TLD_MIN_LEN <= len(suffix) <= HOST_TLD_MAX_LEN):
        return False
    # 子目录后的模块路径是 app.core.main 这种三段标识，不能按多段主机名抹掉。
    if labels[0].lower() == APP_DIR_LABEL and suffix not in _HOST_TLDS:
        return False
    if len(labels) >= HOST_MULTI_LABEL_MIN:
        return True
    return suffix in _HOST_TLDS


def _redact_host_match(match: re.Match[str]) -> str:
    """主机名候选命中时按判定结果替换或保留原文。"""
    token = match.group(0)
    if _looks_like_host(token):
        return "[redacted-host]"
    return token


def redact_text(text: str, *, debug: bool | None = None) -> str:
    """去掉日志中的密钥；非 debug 时同时去掉 URL 与主机名。"""
    redacted = _SECRET_RE.sub(r"\1=[redacted]", text)
    redacted = _SK_RE.sub("[redacted-key]", redacted)
    use_debug = _DEBUG if debug is None else debug
    if use_debug:
        return redacted
    redacted = _URL_RE.sub("[redacted-url]", redacted)
    redacted = _HOST_RE.sub(_redact_host_match, redacted)
    return redacted


class RedactingFormatter(logging.Formatter):
    """格式化日志并按当前 debug 开关脱敏。"""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def setup_logging(debug: bool | None = None) -> None:
    """配置轮转文件日志。默认只记录 ERROR 及以上。"""
    global _DEBUG, _CONFIGURED, _CONFIGURED_PATH
    target_debug = _DEBUG if debug is None else bool(debug)
    target_path = str(log_path())
    if (
        _CONFIGURED
        and target_debug == _DEBUG
        and target_path == _CONFIGURED_PATH
    ):
        return
    _DEBUG = target_debug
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
    for logger_name in ("httpx", "httpcore", "httpx2", "httpcore2", "openai"):
        logging.getLogger(logger_name).setLevel(logging.WARNING)
    _CONFIGURED = True
    _CONFIGURED_PATH = target_path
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
