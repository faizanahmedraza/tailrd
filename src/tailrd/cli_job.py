"""`tailrd job ...` commands: read a job, show what it asks for, ask the follow-up questions."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import typer

from tailrd.apply import collect_answers, make_options, saved_job
from tailrd.cli_common import handle_errors, optional_llm
from tailrd.config import Settings, get_settings
from tailrd.errors import JdIncompleteError, ProfileValidationError
from tailrd.essays.service import (
    AnswerTarget,
    find_tracker_matches,
    list_sheets,
    target_for_application,
    target_for_job,
    write_batch_and_save,
)
from tailrd.gaps.detector import detect_gaps
from tailrd.gaps.service import AnswerChoice, record_answers
from tailrd.generate.answer_writer import QuestionSpec, check_limit
from tailrd.jd.check import check_job
from tailrd.jd.drafts import DraftStore
from tailrd.jd.dupes import find_duplicate
from tailrd.jd.extractor import ExtractResult, complete_jd, extract_jd
from tailrd.jd.intake import get_job_text
from tailrd.llm.base import LlmClient
from tailrd.llm.payload import GuardedLlmClient
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.pipeline import assets_for, rewrite_letters
from tailrd.profile.answers import AnswersLog
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.rag.similar import hints_for
from tailrd.render.engine import TemplateRegistry
from tailrd.tracker.lookup import check_companies, is_submitted, named_in
from tailrd.tracker.repo import TrackerRepo
from tailrd.tracker.shared import blocked_reason, job_of

job_app = typer.Typer(
    help="Read a job description and check it against your profile.", no_args_is_help=True
)

MAX_EARLIER = 5  # earlier applications shown in the warning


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


def _job_input(file: Path | None, paste: bool) -> str | None:
    if paste:
        return typer.get_text_stream("stdin").read()
    if file is None:
        return None
    if not file.is_file():
        raise ProfileValidationError(f"File not found: {file}")
    return file.read_text(encoding="utf-8")


def read_job(
    settings: Settings,
    file: Path | None,
    url: str | None,
    paste: bool,
    no_ai: bool,
    draft: str | None = None,
    *,
    yes: bool = False,
) -> tuple[JobDescription, LlmClient | None]:
    """Get the job from a saved draft, or its text from a file, link or standard input. Shows the
    quick check before the AI is used, and warns about earlier applications."""
    if draft is not None:
        if file is not None or url or paste:
            raise ProfileValidationError("Give either --draft or a job file, --url or --paste.")
        record = DraftStore(settings.data_dir / "drafts").load(draft)
        if record is None:
            raise ProfileValidationError(f"No unfinished job {draft}. See: tailrd job open")
        llm = None if no_ai else optional_llm(settings)
        result = ExtractResult(
            record.result_jd, record.source, record.missing, record.warnings, record.injection_flags
        )
        jd = record.jd or _complete(result)
        if llm is not None:
            quick_check(settings, jd, yes)
        else:
            check_duplicate(settings, jd, yes)
        return jd, llm
    job_text, source_url = get_job_text(_job_input(file, paste), url, proxy=settings.http_proxy)

    llm = None if no_ai else optional_llm(settings)
    warned: set[int | None] = set()
    if llm is not None:
        rough = extract_jd(job_text, None, source_url=source_url).jd  # simple rules, no AI call
        warned = quick_check(settings, rough, yes)
    if llm is not None and not llm.is_local:
        typer.echo(f"Note: the job text is sent to {llm.provider}. Use --no-ai to avoid this.")
    result = extract_jd(job_text, llm, source_url=source_url)
    for warning in result.warnings:
        typer.secho(f"! {warning}", fg=typer.colors.YELLOW)
    jd = _complete(result) if result.missing else result.jd
    check_duplicate(settings, jd, yes, warned)
    return jd, llm


def quick_check(settings: Settings, jd: JobDescription, yes: bool = True) -> set[int | None]:
    """Print go or no-go before AI credits are spent. On a no-go it asks whether to go on, unless
    `yes`. Returns the ids of the earlier applications it named."""
    check = check_job(
        jd, ProfileStore(settings.profile_dir).load(), TrackerRepo(settings.data_dir / "tailrd.db"),
        date.today(), proxy=settings.http_proxy, blocked=blocked_reason(settings, job_of(jd)),
    )  # fmt: skip
    typer.secho(f"\nQuick check (no AI used): {check.verdict}", bold=True)
    colors = {"ok": None, "check": typer.colors.YELLOW, "stop": typer.colors.RED}
    for line in check.lines:
        typer.secho(f"  [{line.state}] {line.question} {line.note}", fg=colors[line.state])
    if (not check.go or check.seen) and not yes and not typer.confirm("Continue anyway?"):
        raise typer.Exit(0)
    return check.seen


def check_duplicate(
    settings: Settings, jd: JobDescription, yes: bool, warned: set[int | None] | None = None
) -> set[int | None]:
    """Warn about earlier work on this job and earlier applications to its company, and ask
    whether to go on. Leaves out the ids in `warned` and returns every id warned about so far."""
    warned = warned or set()
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    notes: dict[int | None, str] = {}
    previous = find_duplicate(repo, jd)
    if previous is not None:
        notes[previous.id] = (
            f"You already worked on this job (#{previous.id}, status: {previous.status})."
        )
    sent = [a for a in repo.list_all() if is_submitted(a)]
    if jd.company.strip():
        check = check_companies(sent, [jd.company])[0]
        same, similar = check.applications, check.similar
    else:  # the rules found no company: look for a known one in the heading of the posting
        head = [line for line in jd.raw_text.splitlines() if line.strip()][:3]
        same, similar = named_in(sent, " ".join(head)), []
    for found, label in ((same, "You already applied to"), (similar, "Similar company name:")):
        for a in found:
            notes.setdefault(a.id, f"{label} {a.company} (#{a.id} {a.role}, status: {a.status}).")
    new = [note for app_id, note in notes.items() if app_id not in warned]
    for note in new[:MAX_EARLIER]:
        typer.secho(f"! {note}", fg=typer.colors.YELLOW)
    if len(new) > MAX_EARLIER:
        typer.secho(f"! ... and {len(new) - MAX_EARLIER} more.", fg=typer.colors.YELLOW)
    if new and not yes and not typer.confirm("Continue anyway?"):
        raise typer.Exit(0)
    return warned | set(notes)


def ask_gap_questions(
    store: ProfileStore, profile: Profile, jd: JobDescription, handled: set[str] | None = None
) -> list[AnswerRecord]:
    """Ask what the profile cannot answer, skipping questions in `handled` (already answered
    for this job). Returns the answers given now."""
    log = AnswersLog(store.answers_path)
    gaps = [
        g
        for g in detect_gaps(
            profile, jd, log.answered(only_saved=True), log.known_gaps(), date.today()
        )
        if g.question.key not in (handled or set())
    ]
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


@job_app.command("check")
@handle_errors
def check(
    file: Path | None = typer.Argument(None, help="Text file with the job description."),
    url: str | None = typer.Option(None, "--url", help="Link to the job posting."),
    paste: bool = typer.Option(False, "--paste", help="Read the job text from standard input."),
    company: str = typer.Option("", "--company", "-c", help="Company, if you know it."),
    role: str = typer.Option("", "--role", "-r", help="Job title, if you know it."),
) -> None:
    """Go or no-go before you spend AI credits: already applied, still open, German level, agency.

    Give --url next to a file or --paste to also check that the job is still open."""
    settings = get_settings()
    job_text, source_url = get_job_text(_job_input(file, paste), url, proxy=settings.http_proxy)
    jd = extract_jd(job_text, None, source_url=source_url).jd
    known = {"company": company.strip(), "role_title": role.strip()}
    quick_check(settings, jd.model_copy(update={k: v for k, v in known.items() if v}))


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
    jd, _ = read_job(settings, file, url, paste, no_ai, yes=yes)
    _print_jd(jd)

    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    if ask:
        ask_gap_questions(store, profile, jd)


@job_app.command("answer")
@handle_errors
def answer_question(
    question: list[str] = typer.Option(
        ...,
        "--question",
        "-q",
        help="Question from the portal (repeat -q to answer multiple in one AI call).",
    ),
    app_id: int | None = typer.Option(None, "--app", help="Tracked application #id to tie to."),
    company: str = typer.Option("", "--company", "-c", help="Company name (when not using --app)."),
    role: str = typer.Option("", "--role", "-r", help="Role title (when not using --app)."),
    limit: int | None = typer.Option(
        None, "--limit", "-l", help="Optional max characters (spaces count)."
    ),
    notes: str = typer.Option("", "--notes", "-n", help="Optional points you want emphasized."),
    jd_file: Path | None = typer.Option(
        None, "--jd-file", help="Optional text file with the job posting."
    ),
    url: str = typer.Option("", "--url", help="Optional link to the job posting."),
    separate: bool = typer.Option(
        False, "--new", help="Create a separate folder even if the tracker has a match."
    ),
) -> None:
    """Write tailored answers to one or more open-ended questions (in 1 AI call) and save them in
    the job folder."""
    settings = get_settings()
    check_limit(limit)
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    repo = TrackerRepo(settings.data_dir / "tailrd.db")

    target: AnswerTarget
    if app_id is not None:
        found = repo.get(app_id)
        if found is None:
            raise ProfileValidationError(f"Application #{app_id} is not in your tracker.")
        target = target_for_application(settings, found)
    else:
        if not company.strip() or not role.strip():
            raise ProfileValidationError("Pass --app <id>, or both --company and --role.")
        matches = [] if separate else find_tracker_matches(repo.list_all(), company, role)
        chosen_app = None
        if matches:
            typer.secho("Found matching application(s) in your tracker:", fg=typer.colors.YELLOW)
            for i, m in enumerate(matches, start=1):
                a = m.application
                typer.echo(f"  [{i}] #{a.id} {a.company} - {a.role} ({a.status}) [{m.label}]")
            typer.echo("  [0] Keep separate (new folder)")
            pick = typer.prompt("Tie answer to which number?", default="1").strip()
            if pick.isdigit() and 1 <= int(pick) <= len(matches):
                chosen_app = matches[int(pick) - 1].application
        if chosen_app is not None:
            target = target_for_application(settings, chosen_app)
        else:
            raw_text = ""
            if jd_file is not None:
                if not jd_file.is_file():
                    raise ProfileValidationError(f"File not found: {jd_file}")
                raw_text = jd_file.read_text(encoding="utf-8")
            text, source = (
                get_job_text(raw_text, url, proxy=settings.http_proxy)
                if raw_text.strip() or url.strip()
                else ("", None)
            )
            target = target_for_job(settings, company, role, text, source)

    llm = optional_llm(settings)
    inputs = collect_answers(AnswersLog(store.answers_path))
    specs = [QuestionSpec(q, limit, notes) for q in question]
    saved_list = write_batch_and_save(
        target,
        profile,
        GuardedLlmClient(llm, profile) if llm is not None else None,
        specs,
        answers=inputs.answers,
        profile_name=ProfileRegistry(settings.data_dir).active().name,
    )
    for saved in saved_list:
        cap = f"{saved.length} / {saved.limit} chars" if saved.limit else f"{saved.length} chars"
        typer.echo(f"\n[{saved.id}] {target.company} - {target.role} ({cap}, {saved.lang.upper()})")
        typer.echo(f"Q: {saved.question}\n{saved.text}")
        for w in saved.warnings:
            typer.secho(f"! {w}", fg=typer.colors.YELLOW)
    typer.echo(f"\nSaved in: {target.store.md_path}")


@job_app.command("open")
@handle_errors
def list_open_jobs() -> None:
    """Jobs you read but never made documents for, oldest first."""
    settings = get_settings()
    tracked = TrackerRepo(settings.data_dir / "tailrd.db").list_all()
    records = DraftStore(settings.data_dir / "drafts").list_open(tracked)
    if not records:
        typer.echo("No unfinished jobs.")
        return
    for r in reversed(records):
        jd = r.shown
        where = jd.source_url or "pasted text"
        typer.echo(
            f"{r.id}  {r.updated_at:%Y-%m-%d}  {jd.company or '?'} | {jd.role_title or '?'} | {where}"
        )


@job_app.command("answers")
@handle_errors
def list_job_answers(
    app_id: int | None = typer.Option(None, "--app", help="Show answers for one tracker #id."),
) -> None:
    """List saved open-ended answers stored in job folders."""
    settings = get_settings()
    if app_id is not None:
        found = TrackerRepo(settings.data_dir / "tailrd.db").get(app_id)
        if found is None:
            raise ProfileValidationError(f"Application #{app_id} is not in your tracker.")
        target = target_for_application(settings, found)
        answers = target.store.load().answers
        if not answers:
            typer.echo(f"No saved answers for #{app_id} {found.company} - {found.role}.")
            return
        typer.echo(f"{found.company} - {found.role} ({target.store.md_path}):")
        for a in answers:
            cap = f"{a.length}/{a.limit}" if a.limit else f"{a.length}"
            typer.echo(f"\n[{a.id}] ({cap} chars, {a.lang.upper()}) {a.question}\n{a.text}")
            if a.sent_text is not None:
                typer.echo("(sent as above)" if a.sent_text == a.text else f"Sent: {a.sent_text}")
        return
    sheets = list_sheets(settings)
    if not sheets:
        typer.echo("No saved application answers yet.")
        return
    for s in sheets:
        tag = f" [tracker #{s.application.id}: {s.application.status}]" if s.application else ""
        typer.echo(f"- {s.company} - {s.role}: {s.count} answer(s){tag} ({s.folder})")


@job_app.command("letter")
@handle_errors
def rewrite_letter(
    app_id: int = typer.Argument(..., help="Number shown by `tracker list`."),
    lang: str = typer.Option(
        "auto", "--lang", help="auto (every language of the CV), de, en or both."
    ),
    letter_layout: str | None = typer.Option(
        None, "--letter-layout", help="Cover letter layout id."
    ),
    signature: bool | None = typer.Option(None, "--signature/--no-signature"),
    place: str | None = typer.Option(None, "--place", help="Place for the date line."),
    attach: list[str] = typer.Option([], "--attach", help="Attachment to list (repeatable)."),
    start_date: str | None = typer.Option(None, "--start-date", help="Earliest start date."),
    docx: bool = typer.Option(True, "--docx/--no-docx", help="Also write an editable Word file."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation."),
) -> None:
    """Write only the cover letter of an application again. Its CV and report stay as they are.

    Give the same --signature, --letter-layout, --attach and --start-date as the first time."""
    settings = get_settings()
    if lang not in ("auto", "de", "en", "both"):
        raise ProfileValidationError("--lang must be auto, de, en or both.")
    found = TrackerRepo(settings.data_dir / "tailrd.db").get(app_id)
    if found is None:
        raise ProfileValidationError(f"Application #{app_id} is not in your tracker.")
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    llm = optional_llm(settings)
    if llm is None:
        raise ProfileValidationError("Writing the letter again needs an AI model.")
    if not llm.is_local and not yes:
        typer.echo(f"The job text and your facts are sent to {llm.provider}, no contact details.")
        if not typer.confirm("Write the letter again?", default=True):
            raise typer.Exit(0)
    jd, records = saved_job(settings, found)
    options = make_options(
        profile, jd, TemplateRegistry(), assets_for(profile, store), date.today(),
        letter_layout=letter_layout, signature=signature, place=place, attachments=attach,
        start_date=start_date, docx=docx,
    )  # fmt: skip
    done = rewrite_letters(
        settings, profile, jd, options, llm, found,
        language=lang,  # type: ignore[arg-type]
        answers=collect_answers(AnswersLog(store.answers_path), records).answers,
        on_progress=lambda message: typer.echo(f"  ... {message}"),
    )  # fmt: skip
    for warning in done.warnings:
        typer.secho(f"! {warning}", fg=typer.colors.YELLOW)
    typer.echo("New cover letter (read it before you send it):")
    for path in done.files.upload_ready:
        typer.echo(f"  {path}")
