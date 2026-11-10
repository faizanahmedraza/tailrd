"""Logging with PII redaction and console output that survives cp1252 terminals."""

from __future__ import annotations

import logging
import re
import sys
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path

run_id_var: ContextVar[str] = ContextVar("run_id", default="-")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s()/.-]{7,}\d")
_LONG_TEXT = 400


def redact(text: str) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _PHONE.sub("[phone]", text)
    if len(text) > _LONG_TEXT:
        text = f"{text[:_LONG_TEXT]}...[{len(text) - _LONG_TEXT} chars omitted]"
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        record.run_id = run_id_var.get()
        return True


def setup_logging(level: str = "INFO", log_dir: Path | None = None) -> None:
    # Reconfigure stdout/stderr so non-ASCII text cannot crash a Windows console.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(run_id)s] %(name)s: %(message)s")
    root = logging.getLogger("tailrd")
    root.handlers.clear()
    root.setLevel(level.upper())
    root.propagate = False

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console.addFilter(RedactingFilter())
    root.addHandler(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / "tailrd.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        file_handler.addFilter(RedactingFilter())
        root.addHandler(file_handler)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"tailrd.{name}")
