"""The review panel: three AI critics comment on a finished application.

The panel only critiques. It never changes a CV, a letter or a score itself; the user can apply
proposed wording from the report page (`review/apply.py`).
Its input is the finished CV and letter content (no name, contact data, photo or signature: those
are added at render time) and the job posting, and every model call goes through
`GuardedLlmClient`. Proposed new wording (`rewrite`) is checked by the fact verifier; wording with
facts that are not in the profile is withheld with the verifier's reason.

Two engines run the same critics with the same prompts:
- `direct`: one guarded model call per critic, no extra dependency.
- `crew`: a CrewAI crew (optional extra `tailrd[crew]`), see `review/crew.py`.
`auto` uses CrewAI when it is installed, else the direct engine.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import Field

from tailrd.config import Settings
from tailrd.errors import TailrdError, VerificationError
from tailrd.generate.verifier import verify_claim
from tailrd.lang.dates import format_period
from tailrd.lang.labels import labels
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.payload import Ledger
from tailrd.llm.prompt_loader import load_prompt
from tailrd.models.base import TailrdModel
from tailrd.models.documents import CvContent, Lang, LetterContent
from tailrd.models.jd import JobDescription
from tailrd.models.review import ReviewNote, Severity
from tailrd.review.apply import apply_wording

MAX_NOTES = 4
EngineName = Literal["direct", "crew"]


class NoteDraft(TailrdModel):
    """One note as the model returns it."""

    where: str = Field(max_length=120)
    issue: str = Field(max_length=600)
    suggestion: str = Field(max_length=600)
    rewrite: str = Field("", max_length=800)
    replaces: str = Field("", max_length=800)
    severity: Severity = "medium"


class NoteList(TailrdModel):
    notes: list[NoteDraft] = Field(default_factory=list)


@dataclass(frozen=True)
class Critic:
    key: str
    name: str
    goal: str

    @property
    def prompt(self) -> str:
        return load_prompt(f"review_{self.key}").text


CRITICS: tuple[Critic, ...] = (
    Critic("recruiter", "Recruiter", "Judge conventions, structure and the first impression."),
    Critic(
        "hiring_manager",
        "Hiring manager",
        "Judge whether the evidence for each must-have convinces.",
    ),
    Critic(
        "ats", "ATS reviewer", "Judge heading and keyword clarity for applicant tracking systems."
    ),
)


@dataclass(frozen=True)
class ReviewInput:
    lang: Lang
    cv: CvContent
    letter: LetterContent | None
    jd: JobDescription


def cv_text(cv: CvContent) -> str:
    """The CV content as plain text, the way a reader sees it (without the personal header)."""
    lab = labels(cv.language)
    lines: list[str] = []
    if cv.summary:
        lines += [lab["summary"].upper(), cv.summary, ""]
    for section in cv.sections:
        lines.append(lab[section.key].upper())
        for item in section.items:
            if section.key == "languages":
                lines.append(": ".join(p for p in (item.title, item.text) if p))
                continue
            head = ", ".join(p for p in (item.title, item.subtitle, item.location) if p)
            span = format_period(item.start, item.end, cv.language, open_end=item.open_end)
            if head:
                lines.append(f"{head} ({span})" if span else head)
            if item.text:
                grade = f"{lab['grade']}: " if section.key == "education" else ""
                lines.append(grade + item.text)
            lines += [f"- {b}" for b in item.bullets]
        lines.append("")
    return "\n".join(lines).strip()


def letter_text(letter: LetterContent) -> str:
    return "\n\n".join([letter.subject, letter.salutation, *letter.paragraphs, letter.closing])


def task_text(inp: ReviewInput) -> str:
    """The user message every critic gets: the rules, then the application."""
    rules = load_prompt("review_task").text.replace("{max_notes}", str(MAX_NOTES))
    parts = [
        rules,
        f"<job_posting>\n{inp.jd.raw_text.strip()}\n</job_posting>",
        f'<cv language="{inp.lang}">\n{cv_text(inp.cv)}\n</cv>',
    ]
    if inp.letter is not None:
        parts.append(f"<cover_letter>\n{letter_text(inp.letter)}\n</cover_letter>")
    return "\n\n".join(parts)


class PanelEngine(Protocol):
    name: EngineName

    def review(self, inp: ReviewInput) -> list[tuple[Critic, NoteList]]: ...


class DirectPanel:
    """One guarded model call per critic. Needs no optional extra."""

    name: EngineName = "direct"

    def __init__(self, llm: LlmClient) -> None:
        self.llm = llm  # already a GuardedLlmClient

    def review(self, inp: ReviewInput) -> list[tuple[Critic, NoteList]]:
        user = task_text(inp)
        return [
            (c, self.llm.complete_json(LlmRequest(c.prompt, user, "write", 0.3), NoteList))
            for c in CRITICS
        ]


def engine_name(settings: Settings) -> EngineName:
    """`auto` uses CrewAI when `tailrd[crew]` is installed, else the direct engine."""
    from tailrd.extras import is_installed, require

    if settings.review_engine == "direct":
        return "direct"
    if settings.review_engine == "crew":
        require("crew")
        return "crew"
    return "crew" if is_installed("crew") else "direct"


def make_engine(settings: Settings, llm: LlmClient) -> PanelEngine:
    if engine_name(settings) == "crew":
        from tailrd.review.crew import CrewPanel

        return CrewPanel(llm)
    return DirectPanel(llm)


def _applicable(draft: NoteDraft, inp: ReviewInput, ledger: Ledger) -> bool:
    """Whether the wording would be accepted now, so the page offers no button that must fail."""
    try:
        apply_wording(inp.cv, inp.letter, draft.replaces, draft.rewrite, ledger, inp.jd)
    except VerificationError:
        return False
    return True


def check_note(critic: Critic, draft: NoteDraft, ledger: Ledger, inp: ReviewInput) -> ReviewNote:
    """Proposed wording must pass the same fact check as generated text, or it is withheld."""
    rewrite, withheld = draft.rewrite.strip(), ""
    if rewrite:
        issues = verify_claim(
            rewrite,
            [],
            ledger,
            inp.lang,
            critic.name,
            whole_ledger=True,
            name_evidence=inp.jd.raw_text,
        )
        if issues:
            withheld = (
                "The proposed wording was not shown: " + "; ".join(i.detail for i in issues) + "."
            )
            rewrite = ""
    return ReviewNote(
        critic=critic.name, where=draft.where.strip(), issue=draft.issue.strip(),
        suggestion=draft.suggestion.strip(), rewrite=rewrite, withheld=withheld,
        severity=draft.severity,
        replaces=draft.replaces.strip() if rewrite and _applicable(draft, inp, ledger) else "",
    )  # fmt: skip


@dataclass
class PanelResult:
    notes: dict[Lang, list[ReviewNote]]
    warnings: list[str]
    engine: EngineName | None = None


def run_panel(
    settings: Settings,
    llm: LlmClient | None,
    ledger: Ledger,
    inputs: list[ReviewInput],
    progress: Callable[[str], None] = lambda _m: None,
) -> PanelResult:
    """Ask the critics about each language. A failure only adds a warning; it never stops a run."""
    if llm is None:
        return PanelResult({}, ["The review panel needs AI, so it was skipped."])
    try:
        engine = make_engine(settings, llm)
    except TailrdError as exc:
        return PanelResult({}, [f"The review panel was skipped: {exc.user_message}"])
    notes: dict[Lang, list[ReviewNote]] = {}
    warnings: list[str] = []
    for inp in inputs:
        tag = f" ({inp.lang.upper()})" if len(inputs) > 1 else ""
        progress(f"Asking the review panel{tag}")
        try:
            reviewed = engine.review(inp)
        except TailrdError as exc:
            warnings.append(f"The review panel gave no answer{tag}: {exc.user_message}")
            continue
        notes[inp.lang] = [
            check_note(critic, d, ledger, inp)
            for critic, found in reviewed
            for d in found.notes[:MAX_NOTES]
        ]
    return PanelResult(notes, warnings, engine.name)


def render_markdown(notes: list[ReviewNote]) -> str:
    """The report section. The heading says plainly that these notes are not scored."""
    lines = [
        "## Second opinions (AI, not scored)",
        "",
        "Three AI reviewers read the finished documents. Their notes are opinions: they do not "
        "change any score. Proposed wording is in your documents only where it says so.",
        "",
    ]
    if not notes:
        lines.append("The reviewers had no notes.")
    for n in notes:
        lines.append(f"- **{n.critic}** ({n.severity}), {n.where}: {n.issue} {n.suggestion}")
        if n.rewrite:
            done = ", now in your documents" if n.applied else ""
            lines.append(f"  - Proposed wording (fact-checked{done}): {n.rewrite}")
        if n.withheld:
            lines.append(f"  - {n.withheld}")
    return "\n".join(lines) + "\n"
