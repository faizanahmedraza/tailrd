"""Output destination syncing (for example onto a Windows drive when working in WSL).

When `TAILRD_LINK_DIR` is set, it becomes the final output folder: any existing files in local
`output/` (excluding `demo/`) are synced there as real files, tracker paths are rebased, and local
`output/` is cleaned so nothing duplicates locally. Clearing `TAILRD_LINK_DIR` switches back to
local `output/`.
"""

from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

from tailrd.errors import OutputPathError
from tailrd.fsutil import ensure_inside
from tailrd.logging_setup import get_logger

log = get_logger("output.mirror")
_SYNC_LOCK = threading.Lock()


@dataclass
class MirrorResult:
    folder: Path | None = None  # the copy of the run folder
    warning: str | None = None


@dataclass
class SyncResult:
    active_dir: Path  # directory Tailrd should write to
    moved_files: int = 0
    warning: str | None = None


def is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


def _same_or_inside(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b)


def _copy_changed(source: Path, target: Path, *, skip_top: set[str] | None = None) -> int:
    """Copy new or updated files from `source` to `target`. Returns number of files synced."""
    copied = 0
    skip = skip_top or set()
    for path in source.rglob("*"):
        rel = path.relative_to(source)
        if rel.parts and rel.parts[0] in skip:
            continue
        dest = target / rel
        if path.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        stat = path.stat()
        if (
            dest.is_file()
            and dest.stat().st_size == stat.st_size
            and (abs(dest.stat().st_mtime - stat.st_mtime) < 2)
        ):
            copied += 1
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        copied += 1
    return copied


def _clean_synced(source: Path, *, skip_top: set[str] | None = None) -> None:
    """Remove all entries inside `source` except skipped top-level folders (such as `demo`)."""
    if not source.is_dir():
        return
    skip = skip_top or set()
    for entry in list(source.iterdir()):
        if entry.name in skip:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink(missing_ok=True)


def _rebase_tracker_runs(db_path: Path | None, source: Path, target: Path) -> None:
    """Point tracker rows whose run_dir lived under `source` to their new home under `target`."""
    if db_path is None or not db_path.is_file():
        return
    from tailrd.tracker.db import connect

    with connect(db_path) as conn:
        rows = conn.execute("SELECT id, run_dir FROM applications WHERE run_dir != ''").fetchall()
        updates: list[tuple[str, int]] = []
        for row in rows:
            raw = str(row["run_dir"])
            try:
                resolved = Path(raw).resolve()
            except OSError:
                continue
            if resolved.is_relative_to(source) and resolved != source:
                rel = resolved.relative_to(source)
                if rel.parts and rel.parts[0] == "demo":
                    continue
                updates.append((str(target / rel), int(row["id"])))
        if updates:
            conn.executemany("UPDATE applications SET run_dir = ? WHERE id = ?", updates)


def has_local_output(output_dir: Path) -> bool:
    """True when local `output_dir` contains any non-demo files or folders."""
    if not output_dir.is_dir():
        return False
    return any(entry.name != "demo" for entry in output_dir.iterdir())


def count_local_files(output_dir: Path, *, limit: int = 51) -> int:
    """Count non-demo files in `output_dir`, stopping early at `limit`."""
    if not output_dir.is_dir():
        return 0
    total = 0
    for entry in output_dir.iterdir():
        if entry.name == "demo":
            continue
        if entry.is_file():
            total += 1
        elif entry.is_dir():
            for p in entry.rglob("*"):
                if p.is_file():
                    total += 1
                    if total >= limit:
                        return total
        if total >= limit:
            return total
    return total


def sync_and_clean_output(
    link_dir: str,
    output_dir: Path,
    *,
    db_path: Path | None = None,
) -> SyncResult:
    """Make `link_dir` the active output folder, moving anything in `output_dir` there first.

    If `link_dir` is empty, `output_dir` stays active. Existing files already in `link_dir` are
    kept; `output_dir/demo` is left untouched. If `link_dir` cannot be used, nothing is deleted
    from `output_dir` and `output_dir` is returned with a warning.
    """
    if not link_dir.strip():
        return SyncResult(active_dir=output_dir)
    target = Path(link_dir.strip()).expanduser()
    with _SYNC_LOCK:
        try:
            source = output_dir.resolve()
            resolved_target = target.resolve()
            if _same_or_inside(resolved_target, source) or _same_or_inside(source, resolved_target):
                return SyncResult(
                    active_dir=output_dir,
                    warning=(
                        f"The output destination {target} must not be the local output folder "
                        "or inside it."
                    ),
                )
            target.mkdir(parents=True, exist_ok=True)
            moved = 0
            if has_local_output(source):
                moved = _copy_changed(source, target, skip_top={"demo"})
                _rebase_tracker_runs(db_path, source, target)
                _clean_synced(source, skip_top={"demo"})
                log.info(
                    "Synced %d file(s) from %s to %s and cleaned local output",
                    moved,
                    source,
                    target,
                )
        except OSError as exc:
            return SyncResult(
                active_dir=output_dir,
                warning=(
                    f"Could not use the output destination {target}: {exc}. "
                    "Using the local output folder instead. Check the folder under Settings."
                ),
            )
    return SyncResult(active_dir=target, moved_files=moved)


def start_background_sync(link_dir: str, output_dir: Path, *, db_path: Path | None = None) -> bool:
    """Start syncing local `output_dir` to `link_dir` in a background thread when files exist."""
    if not link_dir.strip() or not has_local_output(output_dir):
        return False

    def _run() -> None:
        res = sync_and_clean_output(link_dir, output_dir, db_path=db_path)
        if res.warning:
            log.warning("Background output sync: %s", res.warning)

    thread = threading.Thread(target=_run, name="tailrd-output-sync", daemon=True)
    thread.start()
    return True


def resolve_run_dir(output_dir: Path, link_dir: str, run_dir: str) -> Path | None:
    """Safely resolve a tracked application's archive directory against active/local output roots."""
    if not run_dir:
        return None
    raw = Path(run_dir)
    roots: list[Path] = []
    if link_dir.strip():
        roots.append(Path(link_dir.strip()).expanduser())
    roots.append(output_dir)
    for root in roots:
        try:
            candidate = ensure_inside(root, raw)
        except OutputPathError:
            continue
        if candidate.is_dir():
            return candidate
    # Fallback: if run_dir was saved under local `output_dir` before syncing to `link_dir`.
    if link_dir.strip():
        try:
            rel = raw.resolve().relative_to(output_dir.resolve())
            rebased = ensure_inside(
                Path(link_dir.strip()).expanduser(), Path(link_dir.strip()).expanduser() / rel
            )
            if rebased.is_dir():
                return rebased
        except (ValueError, OutputPathError, OSError):
            pass
    return None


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
