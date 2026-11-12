"""Optional copy of the whole output folder, for example onto a Windows drive when working in WSL.

A plain copy is used on purpose: symbolic links made across the WSL boundary show up as empty
files in Windows.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass
class MirrorResult:
    folder: Path | None = None  # the copy of the run folder
    warning: str | None = None


def is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


def _same_or_inside(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b)


def _copy_changed(source: Path, target: Path) -> None:
    for path in source.rglob("*"):
        dest = target / path.relative_to(source)
        if path.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        stat = path.stat()
        if (
            dest.is_file()
            and dest.stat().st_size == stat.st_size
            and (abs(dest.stat().st_mtime - stat.st_mtime) < 2)
        ):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)


def mirror_output(link_dir: str, output_dir: Path, run_dir: Path) -> MirrorResult:
    """Copy everything under `output_dir` to `link_dir`, keeping the same structure.

    Files that are already there and unchanged are skipped; nothing is ever deleted.
    Problems become a warning.
    """
    if not link_dir.strip():
        return MirrorResult()
    target = Path(link_dir.strip()).expanduser()
    try:
        source = output_dir.resolve()
        if _same_or_inside(target.resolve(), source) or _same_or_inside(source, target.resolve()):
            return MirrorResult(
                warning=f"The copy folder {target} must not be the output folder or inside it."
            )
        target.mkdir(parents=True, exist_ok=True)
        _copy_changed(source, target)
    except OSError as exc:
        return MirrorResult(
            warning=f"Could not copy the output folder to {target}: {exc}. Check the folder under Settings."
        )
    return MirrorResult(folder=target / run_dir.resolve().relative_to(source))
