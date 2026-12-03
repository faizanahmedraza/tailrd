"""`tailrd job ...` commands: read a job, show what it asks for, ask the follow-up questions."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import typer

from tailrd.cli_common import handle_errors, optional_llm
from tailrd.config import Settings, get_settings
from tailrd.errors import JdIncompleteError, ProfileValidationError
from tailrd.gaps.detector import detect_gaps
from tailrd.gaps.service import AnswerChoice, record_answers
from tailrd.jd.dupes import find_duplicate
from tailrd.jd.extractor import ExtractResult, complete_jd, extract_jd
from tailrd.jd.intake import get_job_text
from tailrd.llm.base import LlmClient
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.profile.answers import AnswersLog
from tailrd.profile.store import ProfileStore
from tailrd.rag.similar import hints_for
from tailrd.tracker.repo import TrackerRepo

job_app = typer.Typer(
    help="Read a job description and check it against your profile.", no_args_is_help=True
)


def _print_jd(jd: JobDescription) -> None:
    ref = f"{jd.job_id} (generated)" if jd.job_id_generated else jd.job_id
    typer.echo(f"Company:   {jd.company or '-'}")
    typer.echo(f"Role:      {jd.role_title or '-'}")
    typer.echo(f"Reference: {ref}")
    typer.echo(f"Location:  {jd.location or '-'}")
    typer.echo(f"Language:  {jd.language.upper()}   Seniority: {jd.seniority}")
    typer.echo(f"Contact:   {jd.contact_person or '-'}")
    typer.echo(
        f"Photo:     {'the job asks for no photo' if jd.no_photo_requested else 'no restriction found'}"
    )
    typer.echo("Must have:")
    for r in jd.must_have:
        typer.echo(f"  - {r.text} [{r.kind}]")
    typer.echo("Nice to have:")
    for r in jd.nice_to_have:
        typer.echo(f"  - {r.text} [{r.kind}]")
    typer.echo(f"Keywords:  {', '.join(jd.keywords) or '-'}")


def _complete(result: ExtractResult) -> JobDescription:
    company = role = None
    if "company" in result.missing:
        company = typer.prompt("The text does not name the company. Company")
    if "role_title" in result.missing:
        role = typer.prompt("The text does not name the job title. Job title")
    try:
        return complete_jd(result, company=company, role_title=role)
    except JdIncompleteError as exc:
        raise typer.Exit(1) from exc


def read_job(
    settings: Settings, file: Path | None, url: str | None, paste: bool, no_ai: bool
) -> tuple[JobDescription, LlmClient | None]:
    """Get the job text from a file, link or standard input and extract it."""
    text: str | None = None
    if paste:
        text = typer.get_text_stream("stdin").read()
    elif file is not None:
        if not file.is_file():
            raise ProfileValidationError(f"File not found: {file}")
        text = file.read_text(encoding="utf-8")
    job_text, source_url = get_job_text(text, url, proxy=settings.http_proxy)

    llm = None if no_ai else optional_llm(settings)
    if llm is not None and not llm.is_local:
        typer.echo(f"Note: the job text is sent to {llm.provider}. Use --no-ai to avoid this.")
    result = extract_jd(job_text, llm, source_url=source_url)
    for warning in result.warnings:
        typer.secho(f"! {warning}", fg=typer.colors.YELLOW)
    jd = _complete(result) if result.missing else result.jd
    return jd, llm


def check_duplicate(settings: Settings, jd: JobDescription, yes: bool) -> None:
    previous = find_duplicate(TrackerRepo(settings.data_dir / "tailrd.db"), jd)
    if previous is not None:
        typer.secho(
            f"! You already worked on this job (#{previous.id}, status: {previous.status}).",
            fg=typer.colors.YELLOW,
        )
        if not yes and not typer.confirm("Continue anyway?"):
            raise typer.Exit(0)


def ask_gap_questions(
    store: ProfileStore, profile: Profile, jd: JobDescription
) -> list[AnswerRecord]:
    """Ask what the profile cannot answer. Returns the answers given for this job."""
    log = AnswersLog(store.answers_path)
    gaps = detect_gaps(profile, jd, log.answered(only_saved=True), log.known_gaps(), date.today())
    if not gaps:
        typer.echo("\nYour profile covers this job. Nothing to ask.")
        return []

    typer.echo(f"\n{len(gaps)} questions. Press Enter to skip one (it is remembered as a gap).")
    hints = hints_for(
        get_settings(), profile, jd, [(g.question.key, g.question.text) for g in gaps]
    )
    choices: list[AnswerChoice] = []
    for i, gap in enumerate(gaps, start=1):
        tag = "" if gap.required else " (nice to have)"
        prev = hints.answers.get(gap.question.key)
        if prev is not None:
            typer.echo(f'  Earlier, for a similar question you answered: "{prev.answer}"')
        answer = typer.prompt(
            f"[{i}/{len(gaps)}]{tag} {gap.question.text}", default="", show_default=False
        )
        save = bool(answer.strip()) and typer.confirm(
            "  Remember this in your profile for future jobs?", default=False
        )
        choices.append(AnswerChoice(gap.question.key, answer, skip=not answer.strip(), save=save))
    records = record_answers(log, store, gaps, choices, job_ref=jd.job_id)
    answered = sum(r.status == "answered" for r in records)
    typer.echo(f"Saved {answered} answers, {len(records) - answered} skipped.")
    return records


@job_app.command("analyse")
@handle_errors
def analyse(
    file: Path | None = typer.Argument(None, help="Text file with the job description."),
    url: str | None = typer.Option(None, "--url", help="Link to the job posting."),
    paste: bool = typer.Option(False, "--paste", help="Read the job text from standard input."),
    no_ai: bool = typer.Option(False, "--no-ai", help="Read with simple rules only."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Continue even if this job was seen before."
    ),
    ask: bool = typer.Option(True, "--ask/--no-ask", help="Ask follow-up questions."),
) -> None:
    """Read a job, show what it asks for, then ask the questions your profile cannot answer."""
    settings = get_settings()
    jd, _ = read_job(settings, file, url, paste, no_ai)
    _print_jd(jd)
    check_duplicate(settings, jd, yes)

    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    if ask:
        ask_gap_questions(store, profile, jd)
