"""Short emails around an application: the model writes the body from the job and the letter that was
sent, code adds subject, greeting, closing and name. Tailrd never sends them."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from tailrd.errors import ProfileValidationError
from tailrd.generate.answer_writer import AnswerResult, write_answer
from tailrd.lang.closings import CLOSING, salutation, subject_line
from tailrd.lang.dates import format_full_date
from tailrd.lang.detect import detect_language
from tailrd.llm.base import LlmClient
from tailrd.llm.payload import redact_personal
from tailrd.models.documents import EmailKind, Lang
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.render.pdf import analyse_pdf

EMAIL_LABELS: dict[EmailKind, str] = {
    "follow_up": "Follow-up email",
    "thank_you": "Thank-you email after the interview",
    "cold": "Cold email to a founder",
}
EMAIL_LIMIT = 1100
MAX_RECIPIENT = 120
_BODY = re.compile(
    r"^(?:Dear|Sehr geehrte|Guten Tag)[^\n]*\n(.+?)^\s*(?:Kind regards|Mit freundlichen Grüßen)",
    re.DOTALL | re.MULTILINE,
)


def sent_letter(folder: Path, lang: Lang, profile: Profile) -> str:
    """The body of the cover letter in this folder ("" when there is none), in `lang` if there are
    two. The sender's details above the greeting and the name below it are left out."""
    paths = sorted(
        folder.glob("*CoverLetter*.pdf"), key=lambda p: (not p.stem.lower().endswith(f"_{lang}"), p)
    )
    if not paths:
        return ""
    body = _BODY.search(analyse_pdf(paths[0].read_bytes()).text)
    return redact_personal(" ".join(body.group(1).split()), profile, "") if body else ""


def _subject(kind: EmailKind, jd: JobDescription, lang: Lang) -> str:
    role = re.sub(r"\s*\([^)]*\)", "", jd.role_title).strip() or jd.role_title
    if kind == "follow_up":
        line = subject_line(role, jd.job_id, lang, job_id_generated=jd.job_id_generated)
        return f"{'Nachfrage' if lang == 'de' else 'Follow-up'}: {line}"
    if kind == "thank_you":
        thanks = "Vielen Dank für das Gespräch" if lang == "de" else "Thank you for the interview"
        return f"{thanks}: {role}"
    return f"{role} {'bei' if lang == 'de' else 'at'} {jd.company}"


def write_email(
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    kind: EmailKind,
    *,
    letter: str = "",
    sent_on: date | None = None,
    recipient: str = "",
    notes: str = "",
    answers: list[tuple[str, str]] | None = None,
) -> AnswerResult:
    """Write one email. Its facts are checked like those of a form answer. The recipient's name
    and the applicant's name are added here and never sent to the model."""
    recipient = " ".join(recipient.split())
    if len(recipient) > MAX_RECIPIENT:
        raise ProfileValidationError(f"The name can have at most {MAX_RECIPIENT} characters.")
    if kind == "cold" and not recipient:
        raise ProfileValidationError("Enter the founder's name: a cold email needs a real person.")
    lang: Lang = detect_language(letter).lang if letter else jd.language
    facts = list(answers or [])
    if letter:
        facts.append(("What did you write in the cover letter you sent?", letter))
    if sent_on is not None:
        facts.append(("When did you send the application?", format_full_date(sent_on, lang)))
    result = write_answer(
        profile, jd, llm, EMAIL_LABELS[kind], EMAIL_LIMIT,
        answers=facts, notes=notes, prompt="email_write", lang=lang,
    )  # fmt: skip
    if not letter:
        result.warnings.append("No cover letter was found, so only your profile was used.")
    name = recipient or (jd.contact_person if kind == "follow_up" else None)
    result.text = (
        f"{'Betreff' if lang == 'de' else 'Subject'}: {_subject(kind, jd, lang)}\n\n"
        f"{salutation(name, lang)}\n\n{result.text}\n\n{CLOSING[lang]}\n{profile.contact.full_name}"
    )
    result.limit = None
    return result
