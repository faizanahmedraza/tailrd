"""Answers to free-text application questions: the model writes within a character limit, then the
same fact check as the letter and a hard check of the limit are applied."""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import Field

from tailrd.errors import (
    ConfigError,
    LlmUnavailableError,
    ProfileValidationError,
    VerificationError,
)
from tailrd.generate.humanizer import fix_dashes, scan_phrases, sentences
from tailrd.generate.letter_writer import (
    LetterDraft,
    LetterParagraph,
    _issues,
    _trim_unsupported,
)
from tailrd.generate.verifier import Issue
from tailrd.lang.detect import detect_language
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.payload import Ledger, build_ledger
from tailrd.llm.prompt_loader import load_prompt
from tailrd.models.base import TailrdModel
from tailrd.models.documents import Lang
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile

MIN_LIMIT = 50
MAX_LIMIT = 10_000
MAX_QUESTION = 2000
MAX_JD_CHARS = 8000


class AnswerDraft(TailrdModel):
    text: str = ""
    source_ids: list[str] = Field(default_factory=list)


@dataclass
class AnswerResult:
    question: str
    limit: int
    text: str
    lang: Lang
    warnings: list[str] = field(default_factory=list)

    @property
    def length(self) -> int:
        return len(self.text)


def answer_request(
    jd: JobDescription,
    ledger: Ledger,
    lang: Lang,
    question: str,
    limit: int,
    problems: list[str] | None = None,
    previous: str | None = None,
) -> LlmRequest:
    parts = [
        f"Write the answer in {'German' if lang == 'de' else 'English'}.",
        f"Company: {jd.company}\nRole: {jd.role_title}",
        f"<job_posting>\n{jd.raw_text[:MAX_JD_CHARS]}\n</job_posting>",
        f"Candidate facts:\n{ledger.render()}",
        f"Question of the application form:\n{question}",
        f"Character limit: at most {limit} characters including spaces.",
    ]
    if previous:
        parts.append(f"Your previous answer ({len(previous)} characters):\n{previous}")
    if problems:
        parts.append(
            "Your previous answer had these problems. Fix all of them:\n"
            + "\n".join(f"- {p}" for p in problems)
        )
    return LlmRequest(
        system=load_prompt("answer_write").text,
        user="\n\n".join(parts),
        task="write",
        temperature=0.3 if problems else 0.5,
    )


def fit_to_limit(text: str, limit: int) -> str:
    """The longest run of whole sentences within the limit, or a cut at a word boundary."""
    if len(text) <= limit:
        return text
    kept = ""
    for sentence in sentences(text):
        joined = f"{kept} {sentence}".strip()
        if len(joined) > limit:
            break
        kept = joined
    if kept:
        return kept
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") or text[:limit]


def write_answer(
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    question: str,
    limit: int,
    *,
    answers: list[tuple[str, str]] | None = None,
    max_repairs: int = 2,
) -> AnswerResult:
    question = question.strip()
    if not question or len(question) > MAX_QUESTION:
        raise ProfileValidationError(f"Enter the question (up to {MAX_QUESTION} characters).")
    if not MIN_LIMIT <= limit <= MAX_LIMIT:
        raise ProfileValidationError(
            f"The character limit must be between {MIN_LIMIT} and {MAX_LIMIT}."
        )
    if llm is None:
        raise ConfigError(
            "Writing an answer needs an AI model. Turn one on under Settings, then try again."
        )
    guess = detect_language(question).lang
    lang: Lang = guess if guess in ("de", "en") else jd.language
    ledger = build_ledger(profile, answers)
    warnings: list[str] = []

    def draft_for(problems: list[str] | None, previous: str | None) -> AnswerDraft:
        return llm.complete_json(
            answer_request(jd, ledger, lang, question, limit, problems, previous), AnswerDraft
        )

    def check(text: str, sources: list[str]) -> list[Issue]:
        draft = LetterDraft(paragraphs=[LetterParagraph(text=text, source_ids=sources)])
        return _issues(draft, [text], jd, ledger, lang)

    draft = draft_for(None, None)
    text = fix_dashes([draft.text.strip()])[0]
    sources = draft.source_ids
    issues = check(text, sources) if text else []
    repaired = 0

    def problems_of(current: str, found: list[Issue]) -> list[str]:
        notes = [i.describe() for i in found]
        notes += [f.describe() for f in scan_phrases([current], lang)]
        if len(current) > limit:
            notes.append(
                f"it has {len(current)} characters; write at most {limit}, aim for about "
                f"{int(limit * 0.9)}"
            )
        return notes

    notes = problems_of(text, issues)
    while (not text or notes) and repaired < max_repairs:
        repaired += 1
        retry = draft_for(notes or ["the answer was empty"], text or None)
        text = fix_dashes([retry.text.strip()])[0]
        sources = retry.source_ids
        issues = check(text, sources) if text else []
        notes = problems_of(text, issues)

    if not text:
        raise LlmUnavailableError("The AI model gave no answer. Please try again.")
    if issues:
        left_out = ", ".join(dict.fromkeys(i.text for i in issues[:6]))
        kept, trimmed = _trim_unsupported(
            LetterDraft(paragraphs=[LetterParagraph(text=text, source_ids=sources)]), [text], issues
        )
        text = " ".join(kept)
        sources = trimmed.paragraphs[0].source_ids if trimmed.paragraphs else []
        issues = check(text, sources) if text else []
        if not text or issues:
            raise VerificationError(
                "The answer could not be backed by your facts, so none was written: "
                + "; ".join(i.describe() for i in issues[:3]),
                detail=left_out,
            )
        warnings.append(f"Sentences with claims your facts do not back were left out ({left_out}).")
    if len(text) > limit:
        text = fit_to_limit(text, limit)
        warnings.append(f"The answer was shortened to fit the limit of {limit} characters.")
    return AnswerResult(question, limit, text, lang, warnings)
