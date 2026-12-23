"""Change a few settings in the .env file without touching other lines (keys stay as they are)."""

from __future__ import annotations

import re
from pathlib import Path

from tailrd.errors import ProfileValidationError
from tailrd.fsutil import write_atomic

SAFE_VALUE = re.compile(r"^[A-Za-z0-9._:/\-]{0,100}$")
SAFE_KEY_VALUE = re.compile(r"^[A-Za-z0-9._:/\-+=]{0,256}$")
SAFE_FONT_VALUE = re.compile(r"^[A-Za-z0-9 ]{0,50}$")
SAFE_PATH_VALUE = re.compile(r"""^[^\x00-\x1f"'#`$=]{0,260}$""")
SAFE_EMAIL_VALUE = re.compile(r"^[A-Za-z0-9._%+\-@]{0,254}$")
SAFE_ACCOUNTS_VALUE = re.compile(r"^[A-Za-z0-9._%:/@,\-+=]{0,8000}$")
SAFE_CSV_VALUE = re.compile(r"^[A-Za-z0-9_,]{0,100}$")


def check_env_values(values: dict[str, str]) -> None:
    """Raise for a value that could break the .env file or does not fit its setting."""
    for key, value in values.items():
        hint = "Use only letters, digits and . _ : / - in provider and model names."
        if key.endswith("_API_KEY") or key.endswith("_APP_PASSWORD"):
            pattern = SAFE_KEY_VALUE
            hint = "That API key or app password holds characters it cannot have. Copy it again."
        elif key == "TAILRD_DOC_FONT":
            pattern = SAFE_FONT_VALUE
        elif key in ("TAILRD_LINK_DIR", "TAILRD_EXTRA_DOCS_DIR"):
            pattern = SAFE_PATH_VALUE
            hint = "A folder path can have at most 260 characters and none of \" ' # ` $ =."
        elif key == "TAILRD_GMAIL_ADDRESS":
            pattern = SAFE_EMAIL_VALUE
            hint = "Enter a valid Gmail address (for example you@gmail.com)."
        elif key == "TAILRD_GMAIL_ACCOUNTS":
            pattern = SAFE_ACCOUNTS_VALUE
        elif key == "TAILRD_MAIL_FOLDERS":
            pattern = SAFE_CSV_VALUE
        else:
            pattern = SAFE_VALUE
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or not pattern.fullmatch(value):
            raise ProfileValidationError(hint, detail=f"rejected setting: {key}")


def update_env_file(path: Path, values: dict[str, str]) -> None:
    """Set KEY=value lines; existing lines for other keys are kept exactly."""
    check_env_values(values)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    remaining = dict(values)
    out: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and key in remaining:
            out.append(f"{key}={remaining.pop(key)}")
        else:
            out.append(line)
    out.extend(f"{k}={v}" for k, v in remaining.items())
    write_atomic(path, ("\n".join(out) + "\n").encode("utf-8"))
