"""Compare the CVs of two applications line by line."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from tailrd.errors import OutputPathError, ProfileValidationError
from tailrd.fsutil import ensure_inside
from tailrd.output.mirror import resolve_run_dir
from tailrd.render.pdf import analyse_pdf

Kind = Literal["same", "added", "removed"]


@dataclass(frozen=True)
class DiffLine:
    kind: Kind
    text: str


def cv_lines(
    output_dir: Path, run_dir: str, lang: str | None = None, *, link_dir: str = ""
) -> list[str]:
    """Text lines of the archived CV PDF of a run (one language if the run has two)."""
    if not run_dir:
        raise ProfileValidationError("The files of this application are no longer on disk.")
    folder = resolve_run_dir(output_dir, link_dir, run_dir)
    if folder is None:
        # Check if the path escaped all allowed output roots (raises OutputPathError) vs missing dir.
        raw = Path(run_dir)
        roots = (
            [Path(link_dir.strip()).expanduser(), output_dir] if link_dir.strip() else [output_dir]
        )
        inside_any = False
        for root in roots:
            try:
                ensure_inside(root, raw)
                inside_any = True
                break
            except OutputPathError:
                continue
        if not inside_any:
            raise OutputPathError("The output path must stay inside the output folder.")
        raise ProfileValidationError("The files of this application are no longer on disk.")
    pdfs = sorted(
        p
        for p in folder.glob("*.pdf")
        if p.name.startswith("CV_") or "_CV_" in p.name or p.stem.endswith("_CV")
    )
    if lang:
        pdfs = [p for p in pdfs if p.stem.endswith(f"_{lang.upper()}")]
    if not pdfs:
        raise ProfileValidationError("No CV found for this application and language.")
    text = analyse_pdf(pdfs[0].read_bytes()).text
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def diff_lines(old: list[str], new: list[str]) -> list[DiffLine]:
    out: list[DiffLine] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, old, new, autojunk=False
    ).get_opcodes():
        if tag == "equal":
            out += [DiffLine("same", line) for line in old[i1:i2]]
            continue
        out += [DiffLine("removed", line) for line in old[i1:i2]]
        out += [DiffLine("added", line) for line in new[j1:j2]]
    return out
