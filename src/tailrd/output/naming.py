"""Path and filename sanitisation."""

from __future__ import annotations

import re

WINDOWS_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def sanitize_component(raw: str, max_len: int = 60, fallback: str = "unnamed") -> str:
    """Sanitise a string for use as a single file or directory name component.

    Guarantees no directory separators, no Windows reserved names, no forbidden characters,
    and length within max_len (plus up to 1 character for Windows reserved name suffix).
    """
    cleaned = re.sub(r"[\s<>:\"/\\|?*\x00.&+]+", "-", raw.strip())
    cleaned = re.sub(r"[^\w\-]", "-", cleaned)
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")
    if not cleaned:
        cleaned = fallback
    cleaned = cleaned[:max_len].rstrip(" .-")
    if not cleaned:
        cleaned = fallback[:max_len].rstrip(" .-") if fallback else ""
    if cleaned and cleaned.casefold() in WINDOWS_RESERVED:
        cleaned += "_"
    return cleaned
