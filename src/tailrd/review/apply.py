"""Put a reviewer's proposed wording into a finished CV or letter, when the user asks for it.

The wording has to pass the checks the document passed when it was written: the fact verifier, and
the humanizer. Problems the document already had do not count; only new ones refuse it."""

from __future__ import annotations

from collections.abc import Callable

from tailrd.errors import VerificationError
from tailrd.generate.humanizer import Flag, posting_phrases, scan, scan_cv
from tailrd.generate.letter_writer import check_constraints
from tailrd.generate.verifier import verify_claim, verify_cv
from tailrd.lang.detect import language_of_words
from tailrd.llm.payload import Ledger
from tailrd.models.documents import CvContent, LetterContent
from tailrd.models.jd import JobDescription

_END = (".", "!", "?")


def _swap(line: str, old: str, new: str) -> str:
    """`line` with `old` replaced, keeping its way of ending a sentence."""
    if old.endswith(_END) and not new.endswith(_END):
        new += old[-1]
    elif not old.endswith(_END):
        new = new.removesuffix(".")
    return line.replace(old, new)


def _whole_sentences(line: str, old: str) -> bool:
    """Half a sentence cannot be replaced without breaking the other half."""
    before, _, after = line.partition(old)
    return (not before.strip() or before.rstrip().endswith((*_END, ":"))) and (
        not after.strip() or old.endswith(_END)
    )


def swap_wording(
    cv: CvContent, letter: LetterContent | None, old: str, new: str
) -> tuple[CvContent, LetterContent | None] | None:
    """New documents with the passage `old` worded as `new`, or None unless `old` stands exactly
    once in the texts a model writes (summary, job and project bullets, letter paragraphs)."""
    old, new = old.strip().removeprefix("- ").strip(), new.strip().removeprefix("- ").strip()
    if not old or not new or old == new:
        return None
    cv = cv.model_copy(deep=True)
    letter = letter.model_copy(deep=True) if letter is not None else None
    found: list[tuple[str, Callable[[str], None]]] = []
    if cv.summary:
        found.append((cv.summary, lambda text: setattr(cv, "summary", text)))
    lists = [
        item.bullets
        for section in cv.sections
        if section.key in ("experience", "projects")
        for item in section.items
    ]
    if letter is not None:
        lists.append(letter.paragraphs)
    for lines in lists:
        for i, line in enumerate(lines):
            found.append((line, lambda text, _l=lines, _i=i: _l.__setitem__(_i, text)))  # type: ignore[misc]
    hits = [(line, put) for line, put in found if old in line]
    if len(hits) != 1 or hits[0][0].count(old) != 1 or not _whole_sentences(hits[0][0], old):
        return None
    line, put = hits[0]
    put(_swap(line, old, new))
    return cv, letter


def fact_problems(
    cv: CvContent, letter: LetterContent | None, ledger: Ledger, job_text: str
) -> set[str]:
    """What the verifier objects to. A CV bullet is checked against the facts of its own job, so
    wording cannot move a result from one job to another."""
    issues = verify_cv(cv, ledger)
    for i, text in enumerate(letter.paragraphs if letter is not None else []):
        issues += verify_claim(
            text, [], ledger, cv.language, f"paragraph {i + 1}", whole_ledger=True,
            name_evidence=job_text,
        )  # fmt: skip
    return {f"{i.where}: {i.detail}" for i in issues}


def _style_problems(
    cv: CvContent, letter: LetterContent | None, ledger: Ledger, jd: JobDescription
) -> dict[str, str]:
    """Key (the same before and after an edit elsewhere) to message."""
    posting = posting_phrases(jd, ledger.text())
    flags: list[Flag] = scan_cv(cv, cv.language, posting)
    out: dict[str, str] = {}
    if letter is not None:
        flags += scan(letter.paragraphs, cv.language, posting)
        out |= {p: p for p in check_constraints(letter.paragraphs, jd, cv.language)}
    return out | {
        f"{f.rule} {f.text if f.rule in ('phrase', 'starts') else ''} {f.where}": f.describe()
        for f in flags
    }


def apply_wording(
    cv: CvContent,
    letter: LetterContent | None,
    old: str,
    new: str,
    ledger: Ledger,
    jd: JobDescription,
) -> tuple[CvContent, LetterContent | None]:
    """The documents with the proposed wording, or a VerificationError that says why not."""
    edited = swap_wording(cv, letter, old, new)
    if edited is None:
        raise VerificationError(
            "That passage is no longer in your documents as the reviewer read it, so nothing was "
            "changed."
        )
    if language_of_words(new) not in (None, cv.language):
        raise VerificationError(
            "The proposed wording is in another language than the document, so nothing was changed."
        )
    facts = fact_problems(*edited, ledger, jd.raw_text) - fact_problems(
        cv, letter, ledger, jd.raw_text
    )
    # Also on its own: a bullet without sources is a known problem that would hide a new one.
    facts |= {
        i.detail
        for i in verify_claim(
            new, [], ledger, cv.language, "", whole_ledger=True, name_evidence=jd.raw_text
        )
    }
    had = _style_problems(cv, letter, ledger, jd)
    style = [m for k, m in _style_problems(*edited, ledger, jd).items() if k not in had]
    if problems := [*sorted(facts), *style]:
        raise VerificationError(
            "The proposed wording was not applied, and nothing was changed: "
            + "; ".join(problems) + "."
        )  # fmt: skip
    return edited
