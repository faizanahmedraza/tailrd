"""Filesystem helpers: atomic writes and safe paths."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from tailrd.errors import OutputPathError


def write_atomic(path: Path, data: bytes) -> None:
    """Write via a temp file in the same directory, so a crash never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def ensure_inside(base: Path, candidate: Path) -> Path:
    """Resolve candidate and make sure it stays within base."""
    base_resolved = base.resolve()
    resolved = candidate.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise OutputPathError("That path is outside the allowed folder.", detail=str(candidate))
    return resolved
