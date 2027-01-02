"""Cover letter: the model writes the body, code adds subject, salutation and closing, and the same
fact check and style scan as the CV apply."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from tailrd.errors import (
    ConfigError,
    LlmSchemaError,
    LlmUnavailableError,
    VerificationError,
)
from tailrd.generate.cv_writer import experience_is_relevant
from tailrd.generate.humanizer import (
    MAX_WORDS,
    MIN_WORDS,
    Flag,
    fix_dashes,
    posting_phrases,
    rewrite_flagged_sentences,
    scan,
    words,
)
from tailrd.generate.verifier import Issue, verify_claim
from tailrd.lang.closings import CLOSING, salutation, subject_line
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.payload import Ledger, build_ledger
from tailrd.llm.prompt_loader import load_prompt
from tailrd.logging_setup import get_logger
from tailrd.models.base import TailrdModel
from tailrd.models.documents import Lang, LetterContent
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.rag.evidence import EvidenceSelector
from tailrd.skills import (
    canonical_skill,
    looks_german,
    mentions,
    similar_hit,
    translate_skill_to_en,
)
from tailrd.textutil import norm, sentences

log = get_logger("generate.letter")
MAX_JD_CHARS = 8000
TARGET_WORDS = 300  # models write less than they are asked for, so ask for the middle
MAX_LENGTHENINGS = 2
# "& Co." is a legal form only before KG ("GmbH & Co. KG"); in "DO & CO" it is the name itself.
_LEGAL = re.compile(
    r"&\s*co\b\.?(?=\s*(?:kg|ohg)\b)|\b(?:gmbh|ag|se|kg|ohg|ug|ltd|limited|inc|llc|corp|plc)\b\.?"
    r"|(?<!&)(?<!&\s)\bco\b\.?",
    re.IGNORECASE,
)


class LetterParagraph(TailrdModel):
    text: str
    source_ids: list[str] = Field(default_factory=list)


class LetterDraft(TailrdModel):
    paragraphs: list[LetterParagraph] = Field(default_factory=list)
    subject_role: str | None = None


@dataclass
class LetterResult:
    letter: LetterContent
    ledger: Ledger
    source: Literal["llm", "template"]
    warnings: list[str] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)  # style problems that remain
    changes: list[tuple[str, str]] = field(default_factory=list)  # sentences the humanizer rewrote
    repaired: int = 0


def _short_company(company: str) -> str:
    return " ".join(_LEGAL.sub("", company).split()).strip(" ,.")


def _names(text: str, phrase: str, share: float = 0.6) -> bool:
    parts = [w for w in norm(phrase).split() if len(w) >= 3]
    haystack = norm(text)
    return bool(parts) and sum(p in haystack for p in parts) / len(parts) >= share


def check_constraints(
    paragraphs: list[str], jd: JobDescription, lang: Lang | None = None
) -> list[str]:
    text = " ".join(paragraphs)
    problems = []
    if norm(_short_company(jd.company)) not in norm(text):
        problems.append(f"name the company ({jd.company}) in the letter")
    target_lang = lang or jd.language
    # When writing in English for a German posting (or vice versa), the role title should be
    # translated into the letter language rather than forcing a verbatim foreign-language title.
    if target_lang == jd.language and not _names(text, re.sub(r"\(.*?\)", "", jd.role_title)):
        problems.append(f"name the role ({jd.role_title}) in the letter")
    return problems


def letter_request(
    jd: JobDescription,
    ledger: Ledger,
    lang: Lang,
    problems: list[str] | None = None,
    previous_paragraphs: list[str] | None = None,
) -> LlmRequest:
    language = "German" if lang == "de" else "English"
    lang_rule = (
        " Never include a single German word, German skill name, or German job title anywhere in "
        "the letter—translate every matching German skill and the role title into natural English "
        "first, and set `subject_role` to the natural English role title."
        if lang == "en"
        else ""
    )
    parts = [
        f"Write the letter body in {language}.{lang_rule}",
        f"Company: {jd.company}\nRole: {jd.role_title}",
        f"<job_posting>\n{jd.raw_text[:MAX_JD_CHARS]}\n</job_posting>",
        f"Candidate facts:\n{ledger.render()}",
    ]
    if previous_paragraphs:
        parts.append(
            "Your previous draft had these paragraphs:\n"
            + "\n".join(f"[paragraph {i + 1}] {p}" for i, p in enumerate(previous_paragraphs))
        )
    if problems:
        parts.append(
            "Your previous letter had these problems. Fix all of them:\n"
            + "\n".join(f"- {p}" for p in problems)
        )
    return LlmRequest(
        system=load_prompt("letter_write").text,
        user="\n\n".join(parts),
        task="write",
        temperature=0.3 if problems else 0.5,
    )


def _length_note(paragraphs: list[str]) -> str:
    """What to add to a short letter. Models cannot count a whole letter, so give them numbers."""
    have = words(paragraphs)
    each = ", ".join(str(words([p])) for p in paragraphs)
    return (
        f"the letter has only {have} words (per paragraph: {each}). Keep what is there and add "
        f"about {TARGET_WORDS - have} words, mostly to the evidence paragraphs: the situation, what "
        "the candidate did and what came of it, only from the candidate facts and the posting"
    )


def _issues(
    draft: LetterDraft, paragraphs: list[str], jd: JobDescription, ledger: Ledger, lang: Lang
) -> list[Issue]:
    job_facts = f"{jd.company} {jd.role_title} {jd.location or ''}"
    everything = ledger.text()
    out: list[Issue] = []
    for i, text in enumerate(paragraphs):
        sources = draft.paragraphs[i].source_ids if i < len(draft.paragraphs) else []
        out += verify_claim(
            text, sources, ledger, lang, f"paragraph {i + 1}",
            whole_ledger=not sources, extra_evidence=job_facts, name_evidence=jd.raw_text,
        )  # fmt: skip
    # Prose may mention a skill the candidate really has in any paragraph. Numbers, degrees and
    # names must still match the cited facts, and skills the profile lacks are still flagged.
    return [
        i
        for i in out
        if not (
            i.kind == "term"
            and (
                mentions(everything, i.text)
                or norm(i.text) in norm(everything)
                or bool(similar_hit(i.text, everything))
            )
        )
    ]


def _trim_unsupported(
    draft: LetterDraft, paragraphs: list[str], jd: JobDescription, ledger: Ledger, lang: Lang
) -> tuple[list[str], LetterDraft]:
    """The letter without the sentences that hold something the facts do not back.

    Each sentence is checked where it stands: an issue names a skill by its usual name, which the
    sentence may spell differently, so searching for that name can miss the sentence."""
    kept: list[str] = []
    sources: list[LetterParagraph] = []
    for i, text in enumerate(paragraphs):
        cited = draft.paragraphs[i].source_ids if i < len(draft.paragraphs) else []
        backed = [
            s
            for s in sentences(text)
            if not _issues(
                LetterDraft(paragraphs=[LetterParagraph(text=s, source_ids=cited)]),
                [s], jd, ledger, lang,
            )
        ]  # fmt: skip
        if backed:
            joined = " ".join(backed)
            kept.append(joined)
            sources.append(LetterParagraph(text=joined, source_ids=cited))
    return kept, LetterDraft(paragraphs=sources)


def template_letter(profile: Profile, jd: JobDescription, lang: Lang, ledger: Ledger) -> list[str]:
    """Plain letter from the candidate's own facts, used when no AI model is available."""
    asked_raw = [k for k in jd.keywords if mentions(ledger.text(), k)]
    if lang == "en":
        asked = [
            t
            for t in dict.fromkeys(
                canonical_skill(k) or translate_skill_to_en(k) for k in asked_raw
            )
            if not looks_german(t)
        ][:3]
    else:
        asked = asked_raw[:3]
    jobs = sorted(
        [e for e in profile.experience if experience_is_relevant(e, jd)],
        key=lambda e: e.start.sort_key(),
        reverse=True,
    )
    facts = [(e.title, e.company, b.text) for e in jobs for b in e.bullets[:1]][:2]
    role = re.sub(r"\(.*?\)", "", jd.role_title).strip()
    if lang == "de":
        first = f"Ihre Ausschreibung für die Position {role} bei {jd.company}"
        first += (
            f" nennt unter anderem {', '.join(asked)}."
            if asked
            else " passt zu meinem bisherigen Werdegang."
        )
        body = [f"Aus meiner Arbeit als {t} bei {c}: {b}" for t, c, b in facts]
        close = (
            "Ich erläutere Ihnen gern in einem Gespräch, wie diese Erfahrung zu Ihrem Team passt."
        )
    else:
        first = f"Your posting for the {role} role at {jd.company}"
        first += f" asks for {', '.join(asked)}." if asked else " matches my background."
        body = [f"From my work as {t} at {c}: {b}" for t, c, b in facts]
        close = "I would be glad to talk through how this experience fits your team."
    return [first, *body, close]


def _draft(llm: LlmClient, req: LlmRequest, warnings: list[str]) -> LetterDraft | None:
    try:
        return llm.complete_json(req, LetterDraft)
    except (LlmUnavailableError, LlmSchemaError, ConfigError) as exc:
        log.warning("Letter draft failed: %s", exc.detail or exc.user_message)
        warnings.append(
            f"{exc.user_message} A plain template letter was used instead; please edit it."
        )
        return None


def write_letter(
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    lang: Lang,
    *,
    answers: list[tuple[str, str]] | None = None,
    start_date: str | None = None,
    include_ref: bool = False,
    max_repairs: int = 2,
    on_unresolved: Literal["raise", "fallback", "trim"] = "raise",
    evidence: EvidenceSelector | None = None,
) -> LetterResult:
    ledger = build_ledger(profile, answers)
    if start_date:
        ledger.add("extra.start_date", f"Available from: {start_date}")
    warnings: list[str] = []
    # `sent` is what the model sees; checks always use the full `ledger`.
    sent = ledger
    if evidence is not None and llm is not None:
        selection = evidence(ledger, jd)
        sent = selection.ledger
        if note := selection.warning():
            warnings.append(note)
    changes: list[tuple[str, str]] = []

    def wrap(
        paragraphs: list[str],
        source: Literal["llm", "template"],
        flags: list[Flag],
        repaired: int,
        subject_role: str | None = None,
    ) -> LetterResult:
        role_for_subject = jd.role_title
        if subject_role and subject_role.strip():
            cand_role = subject_role.strip()
            if lang != "en" or not looks_german(cand_role):
                role_for_subject = cand_role
        letter = LetterContent(
            language=lang,
            subject=subject_line(
                role_for_subject,
                jd.job_id,
                lang,
                job_id_generated=jd.job_id_generated,
                include_ref=include_ref,
            ),
            salutation=salutation(jd.contact_person, lang),
            paragraphs=paragraphs,
            closing=CLOSING[lang],
        )
        return LetterResult(letter, ledger, source, warnings, flags, changes, repaired)

    draft = _draft(llm, letter_request(jd, sent, lang, None), warnings) if llm is not None else None
    if llm is None or draft is None or not draft.paragraphs:
        if llm is None:
            warnings.append(
                "No AI model used: the letter is a plain template. Edit it before sending."
            )
        paragraphs = template_letter(profile, jd, lang, ledger)
        flags = [f for f in scan(paragraphs, lang) if f.rule != "length"]
        if words(paragraphs) < MIN_WORDS:
            warnings.append(
                f"The template letter has {words(paragraphs)} words; a full letter has {MIN_WORDS} to {MAX_WORDS}."
            )
        return wrap(paragraphs, "template", flags, 0)

    paragraphs = fix_dashes([p.text.strip() for p in draft.paragraphs if p.text.strip()])
    repaired = 0
    posting = posting_phrases(jd, ledger.text())

    def problems_for(d: LetterDraft, paras: list[str]) -> tuple[list[Issue], list[str], list[Flag]]:
        return (
            _issues(d, paras, jd, ledger, lang),
            check_constraints(paras, jd, lang),
            scan(paras, lang, posting),
        )

    issues, constraints, flags = problems_for(draft, paragraphs)
    while (issues or constraints or flags) and repaired < max_repairs:
        repaired += 1
        notes = [i.describe() for i in issues] + constraints + [f.describe() for f in flags]
        if words(paragraphs) < MIN_WORDS:
            notes.append(_length_note(paragraphs))
        retry = _draft(llm, letter_request(jd, sent, lang, notes, paragraphs), warnings)
        if retry is None or not retry.paragraphs:
            break
        draft = retry
        paragraphs = fix_dashes([p.text.strip() for p in retry.paragraphs if p.text.strip()])
        issues, constraints, flags = problems_for(draft, paragraphs)

    if any(f.rule == "phrase" for f in flags):
        result = rewrite_flagged_sentences(paragraphs, lang, llm, sent, posting)
        if result.changes:
            paragraphs = fix_dashes(result.paragraphs)
            changes.extend(result.changes)
            issues, constraints, flags = problems_for(draft, paragraphs)

    unbacked = issues  # told to the model again when the letter has to get longer
    if issues and on_unresolved == "trim":
        # Keep what the facts back: leave out only the sentences that hold something they do not.
        left_out = ", ".join(dict.fromkeys(i.text for i in issues[:6]))
        paragraphs, draft = _trim_unsupported(draft, paragraphs, jd, ledger, lang)
        if paragraphs:
            issues, constraints, flags = problems_for(draft, paragraphs)
            if not issues:
                warnings.append(
                    f"Sentences with claims your facts do not back were left out ({left_out}). "
                    "Check that the letter still reads well."
                )

    if issues or not paragraphs:
        if on_unresolved == "raise":
            raise VerificationError(
                "Some sentences in the letter could not be backed by your facts: "
                + "; ".join(i.describe() for i in issues[:5]),
                detail="\n".join(i.describe() for i in issues),
            )
        warnings.append(
            f"The AI letter contained claims not backed by your facts ({'; '.join(i.describe() for i in issues[:3])}). "
            "A verified template letter was used instead."
        )
        paragraphs = template_letter(profile, jd, lang, ledger)
        flags = [f for f in scan(paragraphs, lang) if f.rule != "length"]
        return wrap(paragraphs, "template", flags, repaired)
    # Last, because the steps above can shorten the letter. A longer draft is taken only when it is
    # no worse in any other check, so length never costs truth or style.
    for _ in range(MAX_LENGTHENINGS if max_repairs else 0):
        if words(paragraphs) >= MIN_WORDS:
            break
        repaired += 1
        notes = [*constraints, *(f.describe() for f in flags), _length_note(paragraphs)]
        notes += [f"leave this out, the facts do not back it: {i.text}" for i in unbacked]
        longer = _draft(llm, letter_request(jd, sent, lang, notes, paragraphs), [])
        if longer is None:
            break
        paras = fix_dashes([p.text.strip() for p in longer.paragraphs if p.text.strip()])
        found = problems_for(longer, paras)
        if (
            words(paragraphs) < words(paras) <= MAX_WORDS
            and not found[0]
            and len(found[1]) <= len(constraints)
            and len(found[2]) <= len(flags)
        ):
            draft, paragraphs, (issues, constraints, flags) = longer, paras, found
        unbacked = [*unbacked, *found[0]]
    for c in constraints:
        warnings.append(f"The letter should still: {c}.")
    # One note per style point the model kept, so the person can find the sentence and change it.
    warnings += [f.message("Cover letter") for f in flags]
    return wrap(paragraphs, "llm", flags, repaired, subject_role=draft.subject_role)
