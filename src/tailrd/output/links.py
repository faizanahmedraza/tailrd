"""Optional symbolic link to each run folder, for example a Windows folder when working in WSL."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tailrd.output.naming import sanitize_component


@dataclass
class LinkResult:
    link: Path | None = None
    warning: str | None = None


def is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


def link_run_folder(link_dir: str, target: Path) -> LinkResult:
    """Create `<link_dir>/<company>_<run>` pointing at the run folder. Problems become a warning."""
    if not link_dir.strip():
        return LinkResult()
    base = Path(link_dir.strip()).expanduser()
    name = f"{sanitize_component(target.parent.name, fallback='company')}_{target.name}"
    link = base / name
    try:
        base.mkdir(parents=True, exist_ok=True)
        if link.is_symlink():
            link.unlink()
        elif link.exists():
            return LinkResult(warning=f"No link was made: {link} already exists.")
        link.symlink_to(target.resolve(), target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        return LinkResult(
            warning=(
                f"Could not create a link in {base}: {exc}. Check the folder under Settings; on "
                "Windows, links need Developer Mode."
            )
        )
    return LinkResult(link=link)
