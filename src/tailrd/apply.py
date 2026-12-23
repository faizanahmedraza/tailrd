"""Shared steps for CLI and UI: collect answers, build options, preview what is sent."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from tailrd.config import Settings
from tailrd.errors import ProfileValidationError, RenderError
from tailrd.essays.service import target_for_application
from tailrd.generate.cv_writer import cv_request, translatable_labels
from tailrd.generate.letter_writer import letter_request
from tailrd.jd.drafts import DraftStore
from tailrd.llm.base import LlmRequest
from tailrd.llm.payload import build_ledger, preview
from tailrd.models.application import Application
from tailrd.models.documents import ApplicationOptions, Lang, PersonalField
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.pipeline import (
    DEFAULT_CV_LAYOUT,
    cv_layout_for,
    default_options,
    languages_of,
    letter_layout_for,
)
from tailrd.profile.answers import AnswersLog
from tailrd.profile.views import ALL_PERSONAL
from tailrd.rag.evidence import EvidenceSelector
from tailrd.render.context import Assets
from tailrd.render.engine import TemplateRegistry

LanguageChoice = Literal["auto", "de", "en", "both"]


@dataclass
class RunInputs:
    answers: list[tuple[str, str]]  # (question, answer) pairs given to the writers as facts
    answer_keys: dict[str, str]  # key to answer, used for blockers
    known_gaps: set[str]


def collect_answers(log: AnswersLog, this_job: list[AnswerRecord] | None = None) -> RunInputs:
    """Saved answers from earlier jobs plus every answer given for this job (saved or not)."""
    merged: dict[str, AnswerRecord] = {
        r.question_key: r for r in log.answered_records(only_saved=True)
    }
    for r in this_job or []:
        if r.status == "answered":
            merged[r.question_key] = r
    answered_now = {r.question_key for r in (this_job or []) if r.status == "answered"}
    return RunInputs(
        answers=[(r.question, r.answer or "") for r in merged.values()],
        answer_keys={k: r.answer or "" for k, r in merged.items()},
        known_gaps={k for k in log.known_gaps() if k not in answered_now},
    )


def saved_job(settings: Settings, app: Application) -> tuple[JobDescription, list[AnswerRecord]]:
    """The posting of a tracked application as it was read, and the answers given for it."""
    record = DraftStore(settings.data_dir / "drafts").find_by_hash(app.jd_hash)
    if record is not None and record.jd is not None:
        return record.jd, record.answers
    jd = target_for_application(settings, app).jd  # from the job text in its folder
    if not jd.raw_text.strip():
        raise ProfileValidationError("The saved job text of this application is gone.")
    return jd, []


def personal_available(
    profile: Profile, registry: TemplateRegistry, layout_id: str
) -> list[PersonalField]:
    """Personal fields that have a value and that the chosen layout can show."""
    allowed = set(registry.get("cv", layout_id).manifest.personal_fields_allowed)
    return [f for f in ALL_PERSONAL if f in allowed and getattr(profile.personal, f)]


def make_options(
    profile: Profile,
    jd: JobDescription,
    registry: TemplateRegistry,
    assets: Assets,
    today: date,
    *,
    language: LanguageChoice = "auto",
    layout: str | None = None,
    letter_layout: str | None = None,
    photo: bool | None = None,
    signature: bool | None = None,
    letter_signature: bool | None = None,
    place: str | None = None,
    on_date: date | None = None,
    personal: set[PersonalField] | None = None,
    interests: bool = False,
    certifications: bool = True,
    docx: bool = True,
    cv_one_page: bool = False,
    attachments: list[str] | None = None,
    start_date: str | None = None,
    include_generated_ref: bool = False,
    font_family: str = "Source Sans 3",
    line_spacing: float = 1.3,
    font_size: float | None = None,
    cv_mode: Literal["tailored", "strict"] = "tailored",
    letter: bool = True,
    review: bool = False,
) -> ApplicationOptions:
    """Proposed defaults with the user's choices on top. Personal fields are always opt-in."""
    base = default_options(profile, jd, registry, assets, today)
    lang_choice: Lang | Literal["both"] = jd.language if language == "auto" else language
    first = languages_of(lang_choice)[0]
    preferred = profile.preferences.preferred_layout
    chosen = layout or (
        preferred
        if preferred and ("cv", preferred) in registry.layouts
        else DEFAULT_CV_LAYOUT[first]
    )
    layout_id = cv_layout_for(registry, chosen, first).manifest.id
    letter_id = letter_layout_for(registry, first, letter_layout).manifest.id
    m = registry.get("cv", layout_id).manifest
    photo_default = (
        m.photo.supported
        and m.photo.default
        and not jd.no_photo_requested
        and assets.photo is not None
    )
    use_photo = photo_default if photo is None else photo
    letter_m = registry.get("letter", letter_id).manifest
    cv_signature = (
        assets.signature is not None and m.signature.default if signature is None else signature
    )
    if letter_signature is not None:
        letter_wants = letter_signature
    elif signature is not None:
        letter_wants = signature
    else:
        letter_wants = assets.signature is not None and letter_m.signature.default
    allowed = set(personal_available(profile, registry, layout_id))
    return ApplicationOptions(
        language=lang_choice,
        layout=layout_id,
        letter_layout=letter_id,
        include_photo=bool(use_photo and m.photo.supported),
        include_signature=bool(cv_signature and m.signature.supported),
        letter_signature=bool(letter_wants and letter_m.signature.supported),
        place=base.place if place is None else place.strip()[:80],
        date=on_date or today,
        include_personal={f for f in (personal or set()) if f in allowed},
        include_interests=interests,
        include_certifications=certifications,
        export_docx=docx,
        cv_one_page=cv_one_page,
        review_panel=review,
        attachments=[a.strip() for a in (attachments or []) if a.strip()],
        start_date=(start_date or "").strip() or None,
        include_generated_ref=include_generated_ref,
        font_family=font_family or "Source Sans 3",
        line_spacing=line_spacing,
        font_size_pt=font_size if font_size and font_size > 0 else None,
        cv_mode=cv_mode,
        include_letter=letter,
    )


def build_preview(
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    answers: list[tuple[str, str]],
    evidence: EvidenceSelector | None = None,
) -> tuple[str, list[LlmRequest]]:
    """Exactly what the first request for each document contains (same fact selection too)."""
    ledger = build_ledger(profile, answers)
    letter_ledger = build_ledger(profile, answers)
    if options.start_date:
        letter_ledger.add("extra.start_date", f"Available from: {options.start_date}")
    if evidence is not None:
        ledger = evidence(ledger, jd).ledger
        letter_ledger = evidence(letter_ledger, jd).ledger
    requests: list[LlmRequest] = []
    for lang in languages_of(options.language):
        requests.append(cv_request(jd, ledger, lang, None, printed=translatable_labels(profile)))
        if options.include_letter:
            requests.append(letter_request(jd, letter_ledger, lang, None))
    if not requests:
        raise RenderError("Nothing to preview.")
    return preview(requests), requests
