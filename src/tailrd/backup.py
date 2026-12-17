"""One ZIP with everything a new computer needs: profiles, tracker, job folders and settings.

API keys, the Gmail app password, proxy and folder paths are never written to a backup.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO

from pydantic import ValidationError

from tailrd import __version__
from tailrd.config import Settings
from tailrd.errors import OutputPathError, ProfileValidationError, TailrdError
from tailrd.fsutil import ensure_inside
from tailrd.output.mirror import SYNC_LOCK
from tailrd.settings_store import check_env_values, update_env_file
from tailrd.tracker.db import connect

FORMAT = 1
MANIFEST = "tailrd-backup.json"
MAX_MANIFEST_BYTES = 100_000
DB_NAME = "tailrd.db"
DATA_ITEMS = (DB_NAME, "profiles.json", "job_search.json", "profile", "profiles", "drafts")
# What the Settings page stores, without secrets and without paths that only fit one computer.
SETTING_FIELDS = (
    "llm_provider",
    "llm_write_model",
    "llm_extract_model",
    "doc_font",
    "doc_line_spacing",
    "doc_font_size",
    "cv_mode",
    "default_layout",
    "default_letter_layout",
    "job_search_enabled",
    "gmail_address",
    "mail_scan_days",
    "mail_folders",
)
NOT_A_BACKUP = "This is not a Tailrd backup, or the file is damaged. Nothing was changed."


@dataclass
class RestoreResult:
    created_at: str  # when the backup was made
    applications: int
    files: int  # files of the job folders
    previous: Path | None = None  # backup of what was here before
    skipped_settings: list[str] = field(default_factory=list)

    @property
    def message(self) -> str:
        text = (
            f"Restored the backup of {self.created_at[:10]}: {self.applications} "
            f"application{'' if self.applications == 1 else 's'} and {self.files} "
            f"file{'' if self.files == 1 else 's'} in job folders."
        )
        if self.previous:
            text += f" Your previous data is saved in {self.previous}."
        if self.skipped_settings:
            text += f" Not restored, please check: {', '.join(self.skipped_settings)}."
        return f"{text} On a new computer, enter your API keys and Gmail app password again."


def backup_name(now: datetime) -> str:
    return f"tailrd-backup-{now:%Y-%m-%d-%H%M%S}.zip"


def _env_name(field_name: str) -> str:
    return str(Settings.model_fields[field_name].validation_alias)


def _files(root: Path) -> Iterator[Path]:
    """Regular files below `root`, without half-written ones and the search index."""
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if not path.name.startswith((".tailrd-", "index.db")):
            yield path


def _members(settings: Settings) -> dict[str, Path]:
    """Every file to save by its name in the ZIP, except the tracker database."""
    found: dict[str, Path] = {}
    for item in DATA_ITEMS:
        path = settings.data_dir / item
        if item == DB_NAME:
            continue
        for file in [path] if path.is_file() else _files(path):
            found[f"data/{file.relative_to(settings.data_dir).as_posix()}"] = file
    for root in dict.fromkeys((settings.effective_output_dir, settings.output_dir)):
        for file in _files(root):
            found.setdefault(f"output/{file.relative_to(root).as_posix()}", file)
    return found


def _snapshot_db(settings: Settings, target: Path) -> None:
    """Copy the tracker while it may be in use, with job folders relative to the output folder."""
    with (
        closing(sqlite3.connect(settings.data_dir / DB_NAME)) as source,
        closing(sqlite3.connect(target)) as copy,
    ):
        source.backup(copy)
    roots = [r.resolve() for r in (settings.effective_output_dir, settings.output_dir)]
    with connect(target) as conn:
        rows = conn.execute("SELECT id, run_dir FROM applications WHERE run_dir != ''").fetchall()
        for row in rows:
            folder = Path(row["run_dir"]).resolve()
            root = next((r for r in roots if folder.is_relative_to(r)), None)
            # A folder outside the output folder is not in the backup, so its link is dropped.
            relative = folder.relative_to(root).as_posix() if root else ""
            conn.execute("UPDATE applications SET run_dir = ? WHERE id = ?", (relative, row["id"]))


def create_backup(settings: Settings, target: IO[bytes], *, keep_damaged: bool = False) -> None:
    """Write the backup ZIP to `target`. `keep_damaged` saves an unreadable tracker as it is."""
    manifest = {
        "format": FORMAT,
        "version": __version__,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "settings": {_env_name(name): str(getattr(settings, name)) for name in SETTING_FIELDS},
    }
    try:
        with (
            SYNC_LOCK,
            tempfile.TemporaryDirectory(prefix="tailrd-") as work,
            zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive,
        ):
            archive.writestr(MANIFEST, json.dumps(manifest, indent=2))
            database = settings.data_dir / DB_NAME
            if database.is_file():
                copy = Path(work) / DB_NAME
                try:
                    _snapshot_db(settings, copy)
                except sqlite3.DatabaseError:
                    if not keep_damaged:
                        raise
                    copy = database
                archive.write(copy, f"data/{DB_NAME}")
            for name, path in _members(settings).items():
                archive.write(path, name)
    except sqlite3.Error as exc:
        raise ProfileValidationError(
            "The tracker database cannot be read, so no backup was made.", detail=str(exc)
        ) from exc
    except OSError as exc:
        raise ProfileValidationError(
            "The backup could not be written. Check the free disk space and try again.",
            detail=str(exc),
        ) from exc


def write_backup(settings: Settings, target: Path, *, keep_damaged: bool = False) -> None:
    """Back up to a new file; an existing file is never replaced, a failed one is removed."""
    try:
        fh = target.open("xb")
    except FileExistsError as exc:
        raise ProfileValidationError(f"{target} already exists. Choose another name.") from exc
    except OSError as exc:
        raise ProfileValidationError(f"Cannot write to {target}.", detail=str(exc)) from exc
    try:
        with fh:
            create_backup(settings, fh, keep_damaged=keep_damaged)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def _read_manifest(archive: zipfile.ZipFile) -> tuple[str, dict[str, str]]:
    """Date and settings of a backup this version can read."""
    info = archive.getinfo(MANIFEST)
    if info.file_size > MAX_MANIFEST_BYTES:
        raise ValueError("manifest too large")
    raw = json.loads(archive.read(info))
    if int(raw["format"]) > FORMAT:
        raise ProfileValidationError(
            "This backup was made by a newer Tailrd. Update Tailrd, then restore it."
        )
    settings = {str(k): str(v) for k, v in dict(raw["settings"]).items()}
    return str(raw["created_at"]), settings


def _checked_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """All files of the backup; refuses names that could end up outside Tailrd's folders."""
    infos = [i for i in archive.infolist() if not i.is_dir() and i.filename != MANIFEST]
    for info in infos:
        top, *rest = info.filename.split("/")
        known = bool(rest) and (top == "output" or (top == "data" and rest[0] in DATA_ITEMS))
        unsafe = any(p in ("", ".", "..") for p in rest) or any(c in info.filename for c in ":\\")
        if not known or unsafe:
            raise ValueError(f"unexpected file name {info.filename!r}")
    return infos


def _good_settings(saved: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Known settings with a valid value by field name, and the names that are not valid."""
    good: dict[str, str] = {}
    skipped: list[str] = []
    for name in SETTING_FIELDS:
        key = _env_name(name)
        if key not in saved:
            continue
        try:
            check_env_values({key: saved[key]})
            Settings.model_validate({key: saved[key]})
        except (TailrdError, ValidationError):
            skipped.append(key)
        else:
            good[name] = saved[key]
    return good, skipped


def _point_to_output(database: Path, output: Path) -> int:
    """Give the tracker rows their folder on this computer; returns the number of applications."""
    with connect(database) as conn:
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("damaged tracker database")
        rows = conn.execute("SELECT id, run_dir FROM applications").fetchall()
        for row in rows:
            if not row["run_dir"]:
                continue
            try:
                folder = str(ensure_inside(output, output / PurePosixPath(row["run_dir"])))
            except OutputPathError:
                folder = ""
            conn.execute("UPDATE applications SET run_dir = ? WHERE id = ?", (folder, row["id"]))
    return len(rows)


def _same(path: Path, info: zipfile.ZipInfo) -> bool:
    if not path.is_file() or path.stat().st_size != info.file_size:
        return False
    crc = 0
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            crc = zlib.crc32(chunk, crc)
    return crc == info.CRC


def _extract(archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.parent / f".tailrd-{info.CRC:08x}.tmp"
    try:
        with archive.open(info) as source, part.open("wb") as out:
            shutil.copyfileobj(source, out)
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def _swap(data_dir: Path, staged: Path, aside: Path) -> None:
    """Exchange the stored data for the staged data; puts everything back if a file is in use."""
    done: list[tuple[Path, Path]] = []
    try:
        for source, target in ((data_dir, aside), (staged, data_dir)):
            for item in DATA_ITEMS:
                if (source / item).exists():
                    (source / item).replace(target / item)
                    done.append((source / item, target / item))
    except OSError:
        for before, after in reversed(done):
            after.replace(before)
        raise


def _save_previous(settings: Settings) -> Path | None:
    """Back up what is here now, so that a restore can be undone by restoring that file."""
    if not (settings.data_dir / DB_NAME).is_file() and not _members(settings):
        return None
    path = settings.data_dir / f"before-restore-{datetime.now():%Y-%m-%d-%H%M%S-%f}.zip"
    write_backup(settings, path, keep_damaged=True)
    return path


def restore_backup(settings: Settings, file: IO[bytes], env_path: Path) -> RestoreResult:
    """Replace profiles, tracker, drafts and settings with the backup, and add its job folders.

    The ZIP is checked completely first. Files in the output folder are never deleted.
    """
    data_dir, output = settings.data_dir, settings.effective_output_dir
    try:
        with zipfile.ZipFile(file) as archive:
            created_at, saved = _read_manifest(archive)
            infos = _checked_members(archive)
            data_dir.mkdir(parents=True, exist_ok=True)
            output.mkdir(parents=True, exist_ok=True)
            size = sum(i.file_size for i in infos)
            if size > min(shutil.disk_usage(p).free for p in (data_dir, output)):
                raise ProfileValidationError("Not enough free disk space to restore this backup.")
            if (bad := archive.testzip()) is not None:
                raise ValueError(f"damaged file {bad!r}")
            good, skipped = _good_settings(saved)
            with tempfile.TemporaryDirectory(
                dir=data_dir, prefix=".restore-", ignore_cleanup_errors=True
            ) as work:
                staged, aside = Path(work) / "new", Path(work) / "old"
                staged.mkdir()
                aside.mkdir()
                documents: list[tuple[zipfile.ZipInfo, Path]] = []
                for info in infos:
                    top, _, rest = info.filename.partition("/")
                    if top == "data":
                        _extract(archive, info, ensure_inside(staged, staged / rest))
                    else:
                        documents.append((info, ensure_inside(output, output / rest)))
                database = staged / DB_NAME
                count = _point_to_output(database, output) if database.is_file() else 0
                previous = _save_previous(settings)
                with SYNC_LOCK:
                    for info, target in documents:
                        if not _same(target, info):
                            _extract(archive, info, target)
                    _swap(data_dir, staged, aside)
    except OSError as exc:
        raise ProfileValidationError(
            "The backup could not be restored: a file is in use, or the disk is full. Your profile "
            "and tracker are unchanged. Close other Tailrd windows and try again.",
            detail=str(exc),
        ) from exc
    except OutputPathError as exc:
        raise ProfileValidationError(NOT_A_BACKUP, detail=exc.detail) from exc
    # RuntimeError: the ZIP has a password. The rest: not a backup, or a damaged one.
    except (
        zipfile.BadZipFile,
        zlib.error,
        sqlite3.Error,
        RuntimeError,
        LookupError,
        TypeError,
        ValueError,
    ) as exc:
        raise ProfileValidationError(NOT_A_BACKUP, detail=str(exc)) from exc
    values = {_env_name(name): value for name, value in good.items()}
    try:
        update_env_file(env_path, values)
    except OSError:
        return RestoreResult(created_at, count, len(documents), previous, [*skipped, *values])
    checked = Settings.model_validate(values)
    for name in good:
        setattr(settings, name, getattr(checked, name))
    return RestoreResult(created_at, count, len(documents), previous, skipped)
