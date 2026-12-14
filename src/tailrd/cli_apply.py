"""`tailrd apply` and `tailrd demo`: from a job text to tailored PDFs and a job-fit report."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import typer

from tailrd.apply import (
    LanguageChoice,
    RunInputs,
    build_preview,
    collect_answers,
    make_options,
    personal_available,
)
from tailrd.cli_common import handle_errors, optional_llm
from tailrd.cli_job import ask_gap_questions, check_duplicate, read_job
from tailrd.config import Settings, get_settings
from tailrd.errors import ProfileValidationError
from tailrd.jd.drafts import DraftStore
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmClient
from tailrd.models.documents import ApplicationOptions, PersonalField
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.paths import SAMPLES_DIR
from tailrd.pipeline import RunResult, assets_for, run_application
from tailrd.profile.answers import AnswersLog
from tailrd.profile.store import ProfileStore
from tailrd.profile.views import ALL_PERSONAL
from tailrd.rag.evidence import make_selector
from tailrd.render.engine import TemplateRegistry

PERSONAL_LABELS: dict[str, str] = {
    "birth_date": "date of birth",
    "birth_place": "place of birth",
    "nationality": "nationality",
    "marital_status": "marital status",
}
LANGUAGES = ("auto", "de", "en", "both")


def _parse_personal(text: str) -> set[PersonalField]:
    chosen: set[PersonalField] = set()
    for part in (p.strip() for p in text.split(",")):
        if not part:
            continue
        if part not in ALL_PERSONAL:
            raise ProfileValidationError(
                f"Unknown personal field '{part}'. Choose from: {', '.join(ALL_PERSONAL)}."
            )
        chosen.add(part)
    return chosen


def _parse_date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ProfileValidationError("The date must look like 2026-11-07.") from exc


def print_report(result: RunResult, jd: JobDescription) -> None:
    """Short job-fit summary and the file locations."""
    typer.secho(f"\n== {jd.role_title} at {jd.company} ==", bold=True)
    first = next(iter(result.analyses.values()), None)
    for lang, a in result.analyses.items():
        if (
            first is not None
            and a is not first
            and a.model_copy(update={"prep": first.prep}) == first
        ):
            typer.echo(f"\nThe {lang.upper()} set has the same scores and next steps.")
            continue
        tag = f" ({lang.upper()})" if len(result.analyses) > 1 else ""
        typer.echo(f"\nApply recommendation{tag}: {a.recommendation}")
        for reason in a.reasons:
            typer.echo(f"  - {reason}")
        typer.echo(
            f"ATS score: {a.ats.score}/100  "
            + ", ".join(f"{k} {v}" for k, v in a.ats.breakdown.items())
        )
        typer.echo(f"  matched: {', '.join(a.ats.matched) or 'none'}")
        typer.echo(f"  missing: {', '.join(a.ats.missing) or 'none'}")
        low, high = a.chance_range
        typer.echo(
            f"Interview chance: {a.interview_chance} (about {low} to {high} percent, an estimate)"
        )
        typer.echo("Next steps:")
        for step in a.next_steps:
            due = f" (by {step.due.isoformat()})" if step.due else ""
            typer.echo(f"  [ ] {step.text}{due}")
    for lang, notes in result.reviews.items():
        tag = f" ({lang.upper()})" if len(result.reviews) > 1 else ""
        typer.secho(f"\nSecond opinions{tag} (AI, not scored):", bold=True)
        for n in notes or []:
            typer.echo(f"  - {n.critic} ({n.severity}), {n.where}: {n.issue} {n.suggestion}")
            if n.rewrite:
                typer.echo(f"      Proposed wording (fact-checked): {n.rewrite}")
            if n.withheld:
                typer.echo(f"      {n.withheld}")
        if not notes:
            typer.echo("  The reviewers had no notes.")
    for warning in result.warnings:
        typer.secho(f"! {warning}", fg=typer.colors.YELLOW)
    typer.echo("\nUpload-ready files:")
    for path in result.files.upload_ready:
        typer.echo(f"  {path}")
    typer.echo(f"Archive (job text, analysis, PDFs): {result.files.archive_dir}")
    if result.link is not None:
        typer.echo(f"Saved to output destination: {result.link}")
    typer.echo(f"Tracker: draft entry #{result.application.id}")


def _consent_for_personal(
    profile: Profile, registry: TemplateRegistry, layout: str, given: set[PersonalField], ask: bool
) -> set[PersonalField]:
    """Personal data is opt-in: only fields named by flag, or confirmed one by one."""
    chosen = set(given)
    if not ask:
        return chosen
    for field in personal_available(profile, registry, layout):
        if field in chosen:
            continue
        label = PERSONAL_LABELS[field]
        if typer.confirm(
            f"Include your {label} on the CV? (optional, usually left out)", default=False
        ):
            chosen.add(field)
    return chosen


def execute(
    settings: Settings,
    store: ProfileStore,
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    *,
    options_for: ApplicationOptions,
    this_job: list[AnswerRecord],
    show_payload: bool,
    confirm: bool,
) -> RunResult:
    """Preview what is sent, confirm, then run the pipeline with live progress."""
    inputs: RunInputs = collect_answers(AnswersLog(store.answers_path), this_job)
    if llm is not None and (show_payload or (confirm and not llm.is_local)):
        shown, _ = build_preview(
            profile, jd, options_for, inputs.answers, make_selector(settings, profile, store)
        )
        kind = "stays on this computer" if llm.is_local else f"is sent to {llm.provider}"
        typer.echo(
            f"\nThis text {kind}. Never sent: photo, signature, name, contact details, birth data."
        )
        if show_payload:
            typer.echo("\n" + shown + "\n")
        if confirm and not typer.confirm("Send it and create the documents?", default=True):
            raise typer.Exit(0)
    return run_application(
        settings,
        profile,
        jd,
        options_for,
        llm,
        answers=inputs.answers,
        answer_keys=inputs.answer_keys,
        known_gaps=inputs.known_gaps,
        on_progress=lambda message: typer.echo(f"  ... {message}"),
    )


@handle_errors
def apply(
    file: Path | None = typer.Argument(None, help="Text file with the job description."),
    url: str | None = typer.Option(None, "--url", help="Link to the job posting."),
    paste: bool = typer.Option(False, "--paste", help="Read the job text from standard input."),
    draft: str | None = typer.Option(
        None, "--draft", help="Continue an unfinished job by its id (see: tailrd job open)."
    ),
    no_ai: bool = typer.Option(False, "--no-ai", help="Write from your own wording, no AI model."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation."),
    lang: str = typer.Option("auto", "--lang", help="auto (same as the job), de, en or both."),
    layout: str | None = typer.Option(None, "--layout", help="CV layout id."),
    letter_layout: str | None = typer.Option(
        None, "--letter-layout", help="Cover letter layout id."
    ),
    photo: bool | None = typer.Option(None, "--photo/--no-photo", help="Put your photo on the CV."),
    signature: bool | None = typer.Option(None, "--signature/--no-signature"),
    place: str | None = typer.Option(None, "--place", help="Place for the date line."),
    on_date: str | None = typer.Option(None, "--date", help="Date for the date line, 2026-11-07."),
    personal: str = typer.Option("", "--personal", help="Comma list: birth_date, nationality ..."),
    interests: bool = typer.Option(False, "--interests", help="Include your interests."),
    certifications: bool = typer.Option(
        True, "--certifications/--no-certifications", help="Include your certifications."
    ),
    docx: bool = typer.Option(
        True, "--docx/--no-docx", help="Also write editable Word files (on by default)."
    ),
    one_page: bool = typer.Option(
        False, "--one-page", help="Keep the CV on one page, or stop with an error."
    ),
    cv_only: bool = typer.Option(False, "--cv-only", help="Write the CV only, no cover letter."),
    cv_mode: str | None = typer.Option(
        None, "--cv-mode", help="tailored (rewritten for the job) or strict (copy of the profile)."
    ),
    attach: list[str] = typer.Option([], "--attach", help="Attachment to list (repeatable)."),
    start_date: str | None = typer.Option(None, "--start-date", help="Earliest start date."),
    show_payload: bool = typer.Option(
        False, "--show-payload", help="Print what is sent to the AI."
    ),
    ask: bool = typer.Option(True, "--ask/--no-ask", help="Ask follow-up questions."),
    review: bool | None = typer.Option(
        None,
        "--review/--no-review",
        help="Ask three AI reviewers for second opinions (about 3 extra AI calls per language; "
        "never scored). Default: TAILRD_REVIEW_PANEL.",
    ),
) -> None:
    """Read a job, then write a tailored CV and cover letter with a job-fit report."""
    settings = get_settings()
    if lang not in LANGUAGES:
        raise ProfileValidationError("--lang must be auto, de, en or both.")
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    chosen_date = _parse_date(on_date)
    chosen_mode = cv_mode or settings.cv_mode
    if chosen_mode not in ("tailored", "strict"):
        raise ProfileValidationError("--cv-mode must be tailored or strict.")
    named_personal = _parse_personal(personal)

    jd, llm = read_job(settings, file, url, paste, no_ai, draft)
    check_duplicate(settings, jd, yes)
    saved = DraftStore(settings.data_dir / "drafts").load(draft) if draft else None
    earlier = saved.answers if saved is not None else []  # answers given before for this job
    asked = (
        ask_gap_questions(store, profile, jd, {r.question_key for r in earlier})
        if ask and not yes
        else []
    )
    records = [*earlier, *asked]

    registry = TemplateRegistry()
    assets = assets_for(profile, store)
    today = date.today()
    choice: LanguageChoice = lang  # type: ignore[assignment]

    def build(personal_fields: set[PersonalField]) -> ApplicationOptions:
        return make_options(
            profile, jd, registry, assets, today,
            language=choice, layout=layout, letter_layout=letter_layout, photo=photo, signature=signature, place=place,
            on_date=chosen_date, personal=personal_fields, interests=interests, docx=docx,
            certifications=certifications,
            cv_one_page=one_page,
            cv_mode=chosen_mode,  # type: ignore[arg-type]
            letter=not cv_only,
            review=(settings.review_panel if review is None else review) and llm is not None,
            attachments=attach, start_date=start_date,
        )  # fmt: skip

    base = build(named_personal)
    consented = _consent_for_personal(
        profile, registry, base.layout, base.include_personal, not yes
    )
    options = build(consented)

    typer.echo(
        f"\nLanguage: {options.language}  Layout: {options.layout}  Letter: {options.letter_layout}  "
        f"Photo: {'yes' if options.include_photo else 'no'}  "
        f"Signature: {'yes' if options.include_signature else 'no'}  "
        f"Date line: {options.place}, {options.date.isoformat()}"
    )
    result = execute(
        settings, store, profile, jd, llm,
        options_for=options, this_job=records, show_payload=show_payload, confirm=not yes,
    )  # fmt: skip
    print_report(result, jd)


@handle_errors
def demo(
    no_ai: bool = typer.Option(False, "--no-ai", help="Skip the AI model."),
    english: bool = typer.Option(False, "--english", help="Use the English sample job."),
) -> None:
    """Run the sample profile against a sample job in both languages. Your own data stays untouched."""
    base = get_settings()
    settings = base.model_copy(
        update={
            "data_dir": base.data_dir / "demo",
            "output_dir": base.output_dir / "demo",
            "link_dir": "",
        }
    )
    store = ProfileStore(settings.profile_dir)
    sample_profile = SAMPLES_DIR / "profile.sample.json"
    job_file = SAMPLES_DIR / ("jd_en.txt" if english else "jd_de.txt")
    if not sample_profile.is_file() or not job_file.is_file():
        raise ProfileValidationError(f"Sample files not found in {SAMPLES_DIR}.")
    profile = Profile.model_validate_json(sample_profile.read_text(encoding="utf-8"))
    store.save(profile)
    typer.echo(
        f"Demo profile: {profile.contact.full_name} (made up). Files go to {settings.output_dir}."
    )

    llm = None if no_ai else optional_llm(settings)
    result_jd = extract_jd(job_file.read_text(encoding="utf-8"), llm)
    jd = result_jd.jd
    registry = TemplateRegistry()
    options = make_options(
        profile, jd, registry, assets_for(profile, store), date.today(), language="both"
    )
    typer.echo(
        f"Job: {jd.role_title} at {jd.company} ({jd.language.upper()}). Creating DE and EN sets."
    )
    result = execute(
        settings, store, profile, jd, llm,
        options_for=options, this_job=[], show_payload=False, confirm=False,
    )  # fmt: skip
    print_report(result, jd)
