"""Answers to free-text application questions: the model writes within a character limit, then the
same fact check as the letter and a hard check of the limit are applied."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import Field

from tailrd.errors import (
    ConfigError,
    LlmUnavailableError,
    ProfileValidationError,
    VerificationError,
)
from tailrd.generate.humanizer import fix_dashes, posting_phrases, scan_copied, scan_phrases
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
from tailrd.textutil import norm, sentences

MIN_LIMIT = 50
MAX_LIMIT = 10_000
MAX_QUESTION = 2000
MAX_NOTES = 2000
MAX_BATCH_QUESTIONS = 15
MAX_JD_CHARS = 8000
# Open-ended questions ("Tell us more about yourself") often come without a limit: aim for a
# readable answer of a few short paragraphs and keep it below this many characters.
OPEN_LIMIT = 1500
NOTES_QUESTION = "Points I want to make in my answer to the question"


@dataclass(frozen=True)
class QuestionSpec:
    question: str
    limit: int | None = None
    notes: str = ""


class AnswerDraft(TailrdModel):
    text: str = ""
    source_ids: list[str] = Field(default_factory=list)
    unconfirmed: list[str] = Field(default_factory=list)  # sentences of text no fact states


class BatchAnswerItem(TailrdModel):
    index: int
    text: str = ""
    source_ids: list[str] = Field(default_factory=list)
    unconfirmed: list[str] = Field(default_factory=list)


class BatchAnswerDraft(TailrdModel):
    answers: list[BatchAnswerItem] = Field(default_factory=list)


@dataclass
class AnswerResult:
    question: str
    limit: int | None  # None: the form gives no limit (OPEN_LIMIT is used as a soft cap)
    text: str
    lang: Lang
    warnings: list[str] = field(default_factory=list)

    @property
    def length(self) -> int:
        return len(self.text)

    @property
    def cap(self) -> int:
        return self.limit or OPEN_LIMIT


def check_limit(limit: int | None) -> None:
    if limit is not None and not MIN_LIMIT <= limit <= MAX_LIMIT:
        raise ProfileValidationError(
            f"The character limit must be between {MIN_LIMIT} and {MAX_LIMIT}."
        )


def parse_limit(text: str) -> int | None:
    """A limit typed into a form: empty means none, anything else must be a whole number."""
    cleaned = text.strip().replace(".", "").replace(",", "")
    if not cleaned:
        return None
    try:
        limit = int(cleaned)
    except ValueError as exc:
        raise ProfileValidationError("The character limit must be a whole number.") from exc
    check_limit(limit)
    return limit


def answer_request(
    jd: JobDescription,
    ledger: Ledger,
    lang: Lang,
    question: str,
    limit: int | None,
    problems: list[str] | None = None,
    previous: str | None = None,
    prompt: str = "answer_write",
) -> LlmRequest:
    posting = (
        f"<job_posting>\n{jd.raw_text[:MAX_JD_CHARS]}\n</job_posting>"
        if jd.raw_text.strip()
        else "No job posting text is available. Say nothing about the company or the role "
        "beyond their names."
    )
    size = (
        f"Character limit: at most {limit} characters including spaces."
        if limit
        else f"No character limit is given: write about 120 to 220 words in two or three short "
        f"paragraphs, at most {OPEN_LIMIT} characters including spaces."
    )
    parts = [
        f"Write the answer in {'German' if lang == 'de' else 'English'}.",
        f"Company: {jd.company}\nRole: {jd.role_title}",
        posting,
        f"Candidate facts:\n{ledger.render()}",
        f"{'Question of the application form' if prompt == 'answer_write' else 'Write this'}:\n"
        f"{question}",
        size,
    ]
    if previous:
        parts.append(f"Your previous answer ({len(previous)} characters):\n{previous}")
    if problems:
        parts.append(
            "Your previous answer had these problems. Fix all of them:\n"
            + "\n".join(f"- {p}" for p in problems)
        )
    return LlmRequest(
        system=load_prompt(prompt).text,
        user="\n\n".join(parts),
        task="write",
        temperature=0.3 if problems else 0.5,
    )


def _paragraphs(text: str) -> list[str]:
    return [
        p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()) if p.strip()
    ]


def _unconfirmed_warning(claims: list[str], text: str) -> list[str]:
    """Ask the user to confirm the sentences the model itself marked as not stated in the facts.
    The fact check finds wrong numbers and names, but not an invented reason or cause."""
    flat = norm(text)
    left = [c.strip() for c in dict.fromkeys(claims) if norm(c) and norm(c) in flat]
    if not left:
        return []
    quoted = " ".join(f'"{c}"' for c in left)
    return [f"Your facts do not say this. Confirm it or take it out before you send: {quoted}"]


def fit_to_limit(text: str, limit: int) -> str:
    """The longest run of whole sentences within the limit, or a cut at a word boundary."""
    if len(text) <= limit:
        return text
    kept_paras: list[str] = []
    for para in _paragraphs(text):
        prefix = ("\n\n".join(kept_paras) + "\n\n") if kept_paras else ""
        kept_para = ""
        for sentence in sentences(para):
            joined = f"{kept_para} {sentence}".strip()
            if len(prefix) + len(joined) > limit:
                break
            kept_para = joined
        if kept_para:
            kept_paras.append(kept_para)
        if len(kept_para) < len(para):
            break
    if kept_paras:
        return "\n\n".join(kept_paras)
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") or text[:limit]


def write_answer(
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    question: str,
    limit: int | None,
    *,
    answers: list[tuple[str, str]] | None = None,
    notes: str = "",
    max_repairs: int = 2,
    prompt: str = "answer_write",
    lang: Lang | None = None,
) -> AnswerResult:
    """Write one answer. `limit` None means the form gives none (open-ended questions); `notes`
    are points the user typed for this answer and count as facts they confirmed. `lang` None
    means the language of the question."""
    question = question.strip()
    notes = notes.strip()
    if not question or len(question) > MAX_QUESTION:
        raise ProfileValidationError(f"Enter the question (up to {MAX_QUESTION} characters).")
    check_limit(limit)
    if len(notes) > MAX_NOTES:
        raise ProfileValidationError(f"Your notes can have at most {MAX_NOTES} characters.")
    if llm is None:
        raise ConfigError(
            "Writing an answer needs an AI model. Turn one on under Settings, then try again."
        )
    lang = lang or _lang_for(question, jd)
    facts = [*(answers or []), *([(NOTES_QUESTION, notes)] if notes else [])]
    ledger = build_ledger(profile, facts)
    posting = posting_phrases(jd, ledger.text())
    cap = limit or OPEN_LIMIT
    warnings: list[str] = []

    def draft_for(problems: list[str] | None, previous: str | None) -> AnswerDraft:
        return llm.complete_json(
            answer_request(jd, ledger, lang, question, limit, problems, previous, prompt),
            AnswerDraft,
        )

    def check(text: str, sources: list[str]) -> list[Issue]:
        paras = _paragraphs(text)
        if not paras:
            return []
        draft = LetterDraft(paragraphs=[LetterParagraph(text=p, source_ids=sources) for p in paras])
        return _issues(draft, paras, jd, ledger, lang)

    def clean(raw: str) -> str:
        paras = _paragraphs(raw)
        return "\n\n".join(fix_dashes(paras)) if paras else ""

    draft = draft_for(None, None)
    text = clean(draft.text)
    sources = draft.source_ids
    unconfirmed = draft.unconfirmed
    issues = check(text, sources) if text else []
    repaired = 0

    def problems_of(current: str, found: list[Issue]) -> list[str]:
        found_notes = [i.describe() for i in found]
        style = scan_phrases(_paragraphs(current), lang, posting=posting)
        found_notes += [f.describe() for f in style]
        if len(current) > cap:
            found_notes.append(
                f"it has {len(current)} characters; write at most {cap}, aim for about "
                f"{int(cap * 0.9)}"
            )
        return found_notes

    problems = problems_of(text, issues)
    while (not text or problems) and repaired < max_repairs:
        repaired += 1
        retry = draft_for(problems or ["the answer was empty"], text or None)
        text = clean(retry.text)
        sources = retry.source_ids
        unconfirmed = retry.unconfirmed
        issues = check(text, sources) if text else []
        problems = problems_of(text, issues)

    if not text:
        raise LlmUnavailableError("The AI model gave no answer. Please try again.")
    if issues:
        left_out = ", ".join(dict.fromkeys(i.text for i in issues[:6]))
        paras = _paragraphs(text)
        kept, trimmed = _trim_unsupported(
            LetterDraft(paragraphs=[LetterParagraph(text=p, source_ids=sources) for p in paras]),
            paras,
            jd,
            ledger,
            lang,
        )
        text = "\n\n".join(kept)
        sources = trimmed.paragraphs[0].source_ids if trimmed.paragraphs else []
        issues = check(text, sources) if text else []
        if not text or issues:
            raise VerificationError(
                "The answer could not be backed by your facts, so none was written: "
                + "; ".join(i.describe() for i in issues[:3]),
                detail=left_out,
            )
        warnings.append(f"Sentences with claims your facts do not back were left out ({left_out}).")
    if len(text) > cap:
        text = fit_to_limit(text, cap)
        warnings.append(f"The answer was shortened to fit the limit of {cap} characters.")
    warnings += _unconfirmed_warning(unconfirmed, text)
    warnings += [f.message("Answer") for f in scan_copied(_paragraphs(text), posting)]
    return AnswerResult(question, limit, text, lang, warnings)


def _lang_for(question: str, jd: JobDescription) -> Lang:
    guess = detect_language(question).lang
    return guess if guess in ("de", "en") else jd.language


def batch_answer_request(
    jd: JobDescription,
    ledger: Ledger,
    items: list[tuple[int, QuestionSpec, Lang]],
    problems_by_index: dict[int, list[str]] | None = None,
    previous_by_index: dict[int, str] | None = None,
) -> LlmRequest:
    posting = (
        f"<job_posting>\n{jd.raw_text[:MAX_JD_CHARS]}\n</job_posting>"
        if jd.raw_text.strip()
        else "No job posting text is available. Say nothing about the company or the role "
        "beyond their names."
    )
    q_blocks: list[str] = []
    for idx, spec, lang in items:
        size = (
            f"Character limit: at most {spec.limit} characters including spaces."
            if spec.limit
            else f"No character limit: write about 120 to 220 words in two or three short "
            f"paragraphs, at most {OPEN_LIMIT} characters including spaces."
        )
        lines = [
            f"Question {idx} (write in {'German' if lang == 'de' else 'English'}):",
            spec.question,
            size,
        ]
        if spec.notes:
            lines.append(f"Candidate notes for question {idx}: {spec.notes}")
        if previous_by_index and previous_by_index.get(idx):
            prev = previous_by_index[idx]
            lines.append(f"Your previous answer for question {idx} ({len(prev)} chars):\n{prev}")
        if problems_by_index and problems_by_index.get(idx):
            lines.append(
                f"Problems in your previous answer for question {idx} (fix all of them):\n"
                + "\n".join(f"- {p}" for p in problems_by_index[idx])
            )
        q_blocks.append("\n".join(lines))
    parts = [
        f"Company: {jd.company}\nRole: {jd.role_title}",
        posting,
        f"Candidate facts:\n{ledger.render()}",
        "Questions to answer:\n\n" + "\n\n".join(q_blocks),
    ]
    return LlmRequest(
        system=load_prompt("answer_write_batch").text,
        user="\n\n".join(parts),
        task="write",
        temperature=0.3 if problems_by_index else 0.5,
    )


def write_answers_batch(
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    questions: list[QuestionSpec],
    *,
    answers: list[tuple[str, str]] | None = None,
    max_repairs: int = 2,
) -> list[AnswerResult]:
    """Write answers to multiple form questions in ONE AI call, then verify and limit-check each."""
    if not questions:
        raise ProfileValidationError(
            f"Enter at least one question (up to {MAX_QUESTION} characters)."
        )
    if len(questions) > MAX_BATCH_QUESTIONS:
        raise ProfileValidationError(
            f"You can answer at most {MAX_BATCH_QUESTIONS} questions in one batch."
        )
    cleaned: list[QuestionSpec] = []
    for i, spec in enumerate(questions, start=1):
        q = spec.question.strip()
        n = spec.notes.strip()
        if not q or len(q) > MAX_QUESTION:
            raise ProfileValidationError(
                f"Question {i}: enter the question (up to {MAX_QUESTION} characters)."
            )
        check_limit(spec.limit)
        if len(n) > MAX_NOTES:
            raise ProfileValidationError(
                f"Question {i}: your notes can have at most {MAX_NOTES} characters."
            )
        cleaned.append(QuestionSpec(q, spec.limit, n))
    if len(cleaned) == 1:
        one = cleaned[0]
        return [
            write_answer(
                profile,
                jd,
                llm,
                one.question,
                one.limit,
                answers=answers,
                notes=one.notes,
                max_repairs=max_repairs,
            )
        ]
    if llm is None:
        raise ConfigError(
            "Writing answers needs an AI model. Turn one on under Settings, then try again."
        )

    facts: list[tuple[str, str]] = list(answers or [])
    indexed: list[tuple[int, QuestionSpec, Lang]] = []
    for i, spec in enumerate(cleaned, start=1):
        indexed.append((i, spec, _lang_for(spec.question, jd)))
        if spec.notes:
            facts.append((f"{NOTES_QUESTION} #{i}", spec.notes))
    ledger = build_ledger(profile, facts)
    posting = posting_phrases(jd, ledger.text())

    def clean_text(raw: str) -> str:
        paras = _paragraphs(raw)
        return "\n\n".join(fix_dashes(paras)) if paras else ""

    def check_one(text: str, sources: list[str], lang: Lang) -> list[Issue]:
        paras = _paragraphs(text)
        if not paras:
            return []
        draft = LetterDraft(paragraphs=[LetterParagraph(text=p, source_ids=sources) for p in paras])
        return _issues(draft, paras, jd, ledger, lang)

    def problems_one(text: str, found: list[Issue], lang: Lang, cap: int) -> list[str]:
        if not text:
            return ["the answer was empty or missing"]
        notes_list = [issue.describe() for issue in found]
        style = scan_phrases(_paragraphs(text), lang, posting=posting)
        notes_list += [f.describe() for f in style]
        if len(text) > cap:
            notes_list.append(
                f"it has {len(text)} characters; write at most {cap}, aim for about {int(cap * 0.9)}"
            )
        return notes_list

    # 1 AI API call for the whole batch
    batch = llm.complete_json(batch_answer_request(jd, ledger, indexed), BatchAnswerDraft)
    by_idx: dict[int, tuple[str, list[str]]] = {}
    unconfirmed: dict[int, list[str]] = {}
    for pos, item in enumerate(batch.answers, start=1):
        key = item.index if 1 <= item.index <= len(indexed) else pos
        if key not in by_idx:
            by_idx[key] = (clean_text(item.text), list(item.source_ids))
            unconfirmed[key] = item.unconfirmed

    repaired = 0
    while repaired < max_repairs:
        bad_items: list[tuple[int, QuestionSpec, Lang]] = []
        bad_problems: dict[int, list[str]] = {}
        bad_previous: dict[int, str] = {}
        for idx, spec, lang in indexed:
            text, sources = by_idx.get(idx, ("", []))
            issues = check_one(text, sources, lang) if text else []
            probs = problems_one(text, issues, lang, spec.limit or OPEN_LIMIT)
            if probs:
                bad_items.append((idx, spec, lang))
                bad_problems[idx] = probs
                if text:
                    bad_previous[idx] = text
        if not bad_items:
            break
        repaired += 1
        retry = llm.complete_json(
            batch_answer_request(jd, ledger, bad_items, bad_problems, bad_previous),
            BatchAnswerDraft,
        )
        valid_ids = {idx for idx, _, _ in bad_items}
        for pos, item in enumerate(retry.answers):
            key = (
                item.index
                if item.index in valid_ids
                else (bad_items[pos][0] if pos < len(bad_items) else -1)
            )
            if key in valid_ids:
                by_idx[key] = (clean_text(item.text), list(item.source_ids))
                unconfirmed[key] = item.unconfirmed

    results: list[AnswerResult] = []
    for idx, spec, lang in indexed:
        text, sources = by_idx.get(idx, ("", []))
        cap = spec.limit or OPEN_LIMIT
        warnings: list[str] = []
        if not text:
            raise LlmUnavailableError(
                f"The AI model gave no answer for question {idx}. Please try again."
            )
        issues = check_one(text, sources, lang)
        if issues:
            left_out = ", ".join(dict.fromkeys(i.text for i in issues[:6]))
            paras = _paragraphs(text)
            kept, trimmed = _trim_unsupported(
                LetterDraft(
                    paragraphs=[LetterParagraph(text=p, source_ids=sources) for p in paras]
                ),
                paras,
                jd,
                ledger,
                lang,
            )
            text = "\n\n".join(kept)
            sources = trimmed.paragraphs[0].source_ids if trimmed.paragraphs else []
            issues = check_one(text, sources, lang) if text else []
            if not text or issues:
                raise VerificationError(
                    f"Question {idx}: the answer could not be backed by your facts, so none was "
                    "written: " + "; ".join(i.describe() for i in issues[:3]),
                    detail=left_out,
                )
            warnings.append(
                f"Sentences with claims your facts do not back were left out ({left_out})."
            )
        if len(text) > cap:
            text = fit_to_limit(text, cap)
            warnings.append(f"The answer was shortened to fit the limit of {cap} characters.")
        warnings += _unconfirmed_warning(unconfirmed.get(idx, []), text)
        warnings += [f.message("Answer") for f in scan_copied(_paragraphs(text), posting)]
        results.append(AnswerResult(spec.question, spec.limit, text, lang, warnings))
    return results
