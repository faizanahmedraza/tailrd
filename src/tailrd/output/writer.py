"""Output writer for tailored CVs, cover letters, and reports."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tailrd.fsutil import ensure_inside, write_atomic
from tailrd.output.naming import WINDOWS_RESERVED, sanitize_component


@dataclass
class DocFile:
    kind: str  # "cv" | "letter"
    lang: str  # "de" | "en"
    content: bytes
    ext: str = "pdf"


@dataclass
class WrittenFiles:
    archive_dir: Path
    archive: list[Path]
    upload_ready: list[Path]


def person_part(full_name: str) -> str:
    """Format a person's name for use in upload-ready filenames (e.g. Lena_Schneider)."""
    cleaned = re.sub(r"\s+", "_", full_name.strip())
    cleaned = re.sub(r"[<>:\"/\\|?*\x00]", "-", cleaned)
    cleaned = re.sub(r"[^\w\-.]", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip(" ._")
    if not cleaned:
        cleaned = "candidate"
    cleaned = cleaned[:60].rstrip(" ._")
    if cleaned.casefold() in WINDOWS_RESERVED:
        cleaned += "_"
    return cleaned


def _role_part(role: str) -> str:
    return sanitize_component(re.sub(r"\([^)]*\)", " ", role), max_len=40, fallback="")


def _full_role_part(role: str, max_len: int = 120) -> str:
    """Full hyphenated role name for history filenames, trimmed only at word boundaries."""
    cleaned = sanitize_component(re.sub(r"\([^)]*\)", " ", role), max_len=max_len + 40, fallback="")
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len + 1].rsplit("-", 1)[0]
    return cut if cut else cleaned[:max_len].rstrip("-")


def archive_dir(base: Path, company: str, role: str, job_id: str = "") -> Path:
    """The folder of one application: <company>/<role>_<job id>. Pass no job id when the posting
    has none, then the folder is just the role."""
    comp = sanitize_component(company, fallback="company")
    parts = (_role_part(role), sanitize_component(job_id, fallback=""))
    return base / comp / ("_".join(p for p in parts if p) or "job")


def write_outputs(
    out: Path,
    company: str,
    full_name: str,
    docs: list[DocFile],
    analyses: Mapping[Any, str],
    jd_text: str,
    role: str = "",
    job_id: str = "",
) -> WrittenFiles:
    """Write the documents into the application's folder and the Word and PDF copies to apply with
    into the company folder.

    The folder name does not change between runs, so a new run replaces the files of the last."""
    base = out
    arch_dir = archive_dir(base, company, role, job_id)
    ensure_inside(base, arch_dir)
    arch_dir.mkdir(parents=True, exist_ok=True)
    company_dir = arch_dir.parent

    person = person_part(full_name)
    all_langs = {d.lang for d in docs} | set(analyses.keys())
    is_multi_lang = len(all_langs) > 1

    role_max = 120
    if os.name == "nt":
        # Keep archive paths below Windows MAX_PATH (260) so Explorer, Word, and Python open them.
        fixed = len(str(arch_dir.resolve())) + 1 + len(person) + len("_CoverLetter__EN.pdf") + 1
        role_max = max(0, min(120, 255 - fixed))
    role_slug = _full_role_part(role, max_len=role_max) if role_max > 0 else ""
    role_suffix = f"_{role_slug}" if role_slug else ""

    archive_paths: list[Path] = []
    upload_ready_paths: list[Path] = []

    for doc in docs:
        kind_name = "CV" if doc.kind == "cv" else "CoverLetter"
        suffix = f"_{doc.lang.upper()}" if is_multi_lang else ""
        arch_name = f"{person}_{kind_name}{role_suffix}{suffix}.{doc.ext}"
        upload_name = f"{kind_name}_{person}{suffix}.{doc.ext}"

        if doc.ext == "pdf":  # Word files go to the company folder only
            arch_target = arch_dir / arch_name
            ensure_inside(arch_dir, arch_target)
            write_atomic(arch_target, doc.content)
            archive_paths.append(arch_target)

        upload_target = company_dir / upload_name
        ensure_inside(base, upload_target)
        write_atomic(upload_target, doc.content)
        upload_ready_paths.append(upload_target)

    for lang, text in sorted(analyses.items()):
        an_name = f"analysis_{lang.upper()}.md" if is_multi_lang else "analysis.md"
        an_target = arch_dir / an_name
        ensure_inside(arch_dir, an_target)
        write_atomic(an_target, text.encode("utf-8"))
        archive_paths.append(an_target)

    jd_target = arch_dir / "jd.txt"
    ensure_inside(arch_dir, jd_target)
    write_atomic(jd_target, jd_text.encode("utf-8"))
    archive_paths.append(jd_target)

    # A rerun may produce other files (another language): drop what the last run left behind.
    for old in arch_dir.iterdir():
        generated = old.suffix == ".pdf" or old.name == "jd.txt" or old.name.startswith("analysis")
        if old.is_file() and generated and old not in archive_paths:
            old.unlink()

    return WrittenFiles(
        archive_dir=arch_dir,
        archive=archive_paths,
        upload_ready=upload_ready_paths,
    )
