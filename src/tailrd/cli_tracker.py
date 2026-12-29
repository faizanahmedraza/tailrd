"""`tailrd tracker ...`: see and update your applications."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import get_args

import typer

from tailrd.apply import collect_answers
from tailrd.cli_common import handle_errors, optional_llm
from tailrd.config import get_settings
from tailrd.errors import ProfileValidationError
from tailrd.essays.service import target_for_application, write_email_and_save
from tailrd.generate.email_writer import EMAIL_LABELS
from tailrd.llm.payload import GuardedLlmClient
from tailrd.mail.models import FOLDER_LABELS
from tailrd.mail.service import apply_proposals, scan
from tailrd.models.application import Application, Status
from tailrd.output.mirror import resolve_run_dir
from tailrd.profile.answers import AnswersLog
from tailrd.profile.documents import (
    clean_staged_files,
    default_stage_dir,
    list_additional_docs,
    stage_upload_files,
)
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.tracker.compare import cv_lines, diff_lines
from tailrd.tracker.export import to_csv
from tailrd.tracker.lookup import check_companies, tracked_companies
from tailrd.tracker.replies import by_cv_version, by_source
from tailrd.tracker.repo import TrackerRepo
from tailrd.tracker.shared import check_may_apply

tracker_app = typer.Typer(help="Track the jobs you applied for.", no_args_is_help=True)
STATUSES: tuple[str, ...] = get_args(Status)


def _check_status(value: str) -> Status:
    if value not in STATUSES:
        raise ProfileValidationError(f"Status must be one of: {', '.join(STATUSES)}.")
    return value  # type: ignore[return-value]


def _parse_day(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ProfileValidationError("The date must look like 2026-11-20.") from exc


@tracker_app.command("list")
@handle_errors
def list_applications(
    status: str | None = typer.Option(None, "--status", help="Show only this status."),
) -> None:
    """List your applications, newest first."""
    repo = TrackerRepo(get_settings().data_dir / "tailrd.db")
    rows = repo.list_all(_check_status(status) if status else None)
    if not rows:
        typer.echo("No applications yet.")
        return
    for a in rows:
        applied = a.applied_on.isoformat() if a.applied_on else "-"
        typer.echo(f"#{a.id:<4} {a.status:<10} {applied:<11} {a.company} | {a.role} | {a.job_id}")


def _app_dict(a: Application) -> dict[str, object]:
    return {
        "id": a.id,
        "company": a.company,
        "role": a.role,
        "status": a.status,
        "applied_on": a.applied_on.isoformat() if a.applied_on else None,
    }


@tracker_app.command("check")
@handle_errors
def check(
    companies: list[str] = typer.Argument(
        None, help="Company names to look up. Leave empty to list every tracked company."
    ),
    as_json: bool = typer.Option(True, "--json/--text", help="Print JSON (default) or text."),
) -> None:
    """Check whether you already applied to these companies (legal forms and case ignored)."""
    apps = TrackerRepo(get_settings().data_dir / "tailrd.db").list_all()
    if not companies:
        listed = tracked_companies(apps)
        if as_json:
            typer.echo(json.dumps([vars(c) for c in listed], ensure_ascii=False, indent=2))
            return
        for c in listed:
            mark = "applied" if c.applied else "not sent"
            typer.echo(f"{', '.join(c.names)} ({mark}: {', '.join(c.statuses)})")
        return
    results = check_companies(apps, companies)
    if as_json:
        payload = [
            {
                "company": r.query,
                "already_applied": r.already_applied,
                "has_draft": r.has_draft,
                "applications": [_app_dict(a) for a in r.applications],
                "similar": [_app_dict(a) for a in r.similar],
            }
            for r in results
        ]
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    for r in results:
        verdict = "already applied" if r.already_applied else "not applied yet"
        typer.echo(f"{r.query}: {verdict}")
        for a in r.applications:
            typer.echo(f"  #{a.id} {a.status} {a.role}")
        for a in r.similar:
            typer.echo(f"  similar: #{a.id} {a.company} | {a.role} ({a.status})")


@tracker_app.command("set")
@handle_errors
def set_status(
    app_id: int = typer.Argument(..., help="Number shown by `tracker list`."),
    status: str = typer.Argument(..., help=f"One of: {', '.join(STATUSES)}."),
    note: str | None = typer.Option(None, "--note", help="Replace the note."),
    follow_up: str | None = typer.Option(None, "--follow-up", help="Reminder date, 2026-11-20."),
    link: str | None = typer.Option(None, "--link", help="Link to the job posting."),
    found_on: str | None = typer.Option(
        None, "--found-on", help="Where you found the job, for example LinkedIn."
    ),
    salary: str | None = typer.Option(None, "--salary", help="Salary given in the application."),
    sent_file: list[str] = typer.Option(
        [], "--sent-file", help="Name of a file you uploaded (repeatable)."
    ),
) -> None:
    """Change the status of one application, and record how it was sent."""
    settings = get_settings()
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    chosen, day = _check_status(status), _parse_day(follow_up)
    if current := repo.get(app_id):
        check_may_apply(settings, current, chosen)
    repo.set_details(
        app_id, job_url=link, source=found_on, salary=salary,
        files_sent=", ".join(Path(f).name for f in sent_file) if sent_file else None,
    )  # fmt: skip
    updated = repo.set_status(app_id, chosen, date.today(), note, day)
    if updated is None:
        raise ProfileValidationError(f"No application with number {app_id}.")
    reminder = f" Follow up on {updated.follow_up_on}." if updated.follow_up_on else ""
    typer.echo(f"#{updated.id} is now {updated.status}.{reminder}")


def _get_app(app_id: int) -> Application:
    app = TrackerRepo(get_settings().data_dir / "tailrd.db").get(app_id)
    if app is None:
        raise ProfileValidationError(f"No application with number {app_id}.")
    return app


@tracker_app.command("show")
@handle_errors
def show(app_id: int = typer.Argument(..., help="Number shown by `tracker list`.")) -> None:
    """Everything recorded about one application, with its status history."""
    app = _get_app(app_id)
    typer.echo(f"#{app.id} {app.company} | {app.role} | {app.status}")
    for label, value in (
        ("Job link", app.job_url),
        ("Found on", app.source),
        ("Salary given", app.salary),
        ("Files sent", app.files_sent),
        ("CV version", app.cv_version),
        ("Follow up on", app.follow_up_on),
        ("Note", app.notes),
    ):
        typer.echo(f"  {label + ':':<14}{value or '-'}")
    typer.echo("  History:")
    repo = TrackerRepo(get_settings().data_dir / "tailrd.db")
    for step in repo.histories().get(app_id, []):
        day = step.at.astimezone().date().isoformat() if step.at else "date unknown"
        typer.echo(f"    {day:<13}{step.status}")


@tracker_app.command("replies")
@handle_errors
def replies() -> None:
    """How many applications led to an interview, per job board and per CV version."""
    repo = TrackerRepo(get_settings().data_dir / "tailrd.db")
    apps, histories = repo.list_all(), repo.histories()
    for title, rates in (
        ("Where you found the job", by_source(apps, histories)),
        ("CV version", by_cv_version(apps, histories)),
    ):
        typer.echo(title)
        for r in rates:
            typer.echo(
                f"  {r.name}: {r.sent} sent, {r.interviews} interviews ({r.percent}), "
                f"{r.rejected} rejected, {r.no_answer} no answer"
            )
        if not rates:
            typer.echo("  Nothing sent yet.")


@tracker_app.command("email")
@handle_errors
def email(
    app_id: int = typer.Argument(..., help="Number shown by `tracker list`."),
    kind: str = typer.Option("follow-up", "--kind", "-k", help="follow-up, thank-you or cold."),
    to: str = typer.Option("", "--to", help="Name for the greeting (needed for a cold email)."),
    notes: str = typer.Option("", "--notes", "-n", help="Your points, such as what you discussed."),
) -> None:
    """Draft a short email from the job and the letter you sent. Tailrd never sends it."""
    settings = get_settings()
    chosen = next((k for k in EMAIL_LABELS if k == kind.replace("-", "_")), None)
    if chosen is None:
        raise ProfileValidationError("--kind must be follow-up, thank-you or cold.")
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    target = target_for_application(settings, _get_app(app_id))
    llm = optional_llm(settings)
    draft = write_email_and_save(
        target, profile, GuardedLlmClient(llm, profile) if llm is not None else None, chosen,
        recipient=to, notes=notes,
        answers=collect_answers(AnswersLog(store.answers_path)).answers,
        profile_name=ProfileRegistry(settings.data_dir).active().name,
    )  # fmt: skip
    typer.echo(draft.text)
    for warning in draft.warnings:
        typer.secho(f"! {warning}", fg=typer.colors.YELLOW)
    typer.echo(f"\nNot sent. Read it, then send it yourself. Saved in: {target.store.md_path}")


@tracker_app.command("sent-answers")
@handle_errors
def sent_answers(
    app_id: int = typer.Argument(..., help="Number shown by `tracker list`."),
    file: Path = typer.Argument(
        ..., help='JSON list like [{"question": "...", "answer": "..."}], or - for standard input.'
    ),
) -> None:
    """Keep the form answers exactly as you sent them (read them with: tailrd job answers --app)."""
    app = _get_app(app_id)
    try:
        raw = sys.stdin.buffer.read() if str(file) == "-" else file.read_bytes()
        items = json.loads(raw.decode("utf-8-sig"))
        pairs = [(str(i["question"]), str(i["answer"])) for i in items]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ProfileValidationError(
            'Pass a JSON list like [{"question": "...", "answer": "..."}].', detail=str(exc)
        ) from exc
    saved = target_for_application(get_settings(), app).store.record_sent(
        pairs, company=app.company, role=app.role, application_id=app.id
    )
    typer.echo(f"Saved {len(saved)} sent answer(s) for #{app_id}.")


@tracker_app.command("due")
@handle_errors
def due() -> None:
    """Applications whose follow-up date has come."""
    rows = TrackerRepo(get_settings().data_dir / "tailrd.db").due(date.today())
    if not rows:
        typer.echo("Nothing to follow up on.")
        return
    for a in rows:
        typer.echo(f"#{a.id:<4} follow up since {a.follow_up_on}: {a.company} | {a.role}")


@tracker_app.command("export")
@handle_errors
def export(
    out: Path | None = typer.Option(None, "--out", help="File to write (default: print)."),
) -> None:
    """Write all applications as CSV."""
    csv_text = to_csv(TrackerRepo(get_settings().data_dir / "tailrd.db").list_all())
    if out is None:
        typer.echo(csv_text, nl=False)
        return
    out.write_text(csv_text, encoding="utf-8", newline="")
    typer.echo(f"Wrote {out}")


@tracker_app.command("diff")
@handle_errors
def diff(
    old: int = typer.Argument(..., help="Application number of the first CV."),
    new: int = typer.Argument(..., help="Application number of the second CV."),
    lang: str | None = typer.Option(None, "--lang", help="de or en, when a run has both."),
) -> None:
    """Show what changed between the CVs of two applications."""
    settings = get_settings()
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    first, second = repo.get(old), repo.get(new)
    if first is None or second is None:
        raise ProfileValidationError("One of these application numbers does not exist.")
    marks = {"same": "  ", "added": "+ ", "removed": "- "}
    for line in diff_lines(
        cv_lines(settings.output_dir, first.run_dir, lang, link_dir=settings.link_dir),
        cv_lines(settings.output_dir, second.run_dir, lang, link_dir=settings.link_dir),
    ):
        typer.echo(marks[line.kind] + line.text)


@tracker_app.command("scan-mail")
@handle_errors
def scan_mail(
    days: int | None = typer.Option(
        None,
        "--days",
        min=1,
        max=365,
        help="Look back this many days (default: TAILRD_MAIL_SCAN_DAYS).",
    ),
    folders: str | None = typer.Option(
        None,
        "--folders",
        help="Comma-separated Gmail folders: primary,updates,spam,trash,all_mail (default: TAILRD_MAIL_FOLDERS).",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Apply all proposed status updates immediately instead of only previewing them.",
    ),
    explain: bool = typer.Option(
        False,
        "--explain",
        help="Also list emails that were set aside: replies matching no tracked application, "
        "and emails about a tracked company whose meaning was unclear.",
    ),
) -> None:
    """Scan Gmail (Primary, Updates, Spam, Trash, All Mail) for employer replies."""
    settings = get_settings()
    chosen_folders = [f.strip() for f in folders.split(",") if f.strip()] if folders else None
    result = scan(settings, folders=chosen_folders, days=days)
    folder_names = ", ".join(FOLDER_LABELS[f] for f in result.folders)
    typer.echo(
        f"Checked {result.read} email(s) in {folder_names}: "
        f"{len(result.proposals)} proposed update(s)."
    )
    if explain and result.skipped_notes:
        typer.echo("Set aside:")
        for note in result.skipped_notes:
            typer.echo(f"  - {note}")
    elif result.unmatched:
        typer.echo(
            f"{len(result.unmatched)} employer repl{'y' if len(result.unmatched) == 1 else 'ies'} "
            "matched no tracked application (see --explain)."
        )
    if not result.proposals:
        return
    for p in result.proposals:
        day = p.received.date().isoformat() if p.received else "-"
        tag = f"[{p.folder_label}!]" if p.misfiled else f"[{p.folder_label}]"
        typer.echo(
            f"  {tag:<10} #{p.app_id} {p.company} | {p.role}: "
            f"{p.current_status} -> {p.proposed_status} ({day}, {p.kind_label}: {p.evidence!r})"
        )
        typer.echo(f"             from={p.sender!r} subject={p.subject!r}")
        if p.other_profile:
            typer.secho(
                f"    CHECK: your profile '{p.other_profile}' has the same job. Not applied with "
                "--apply; decide in the web UI at /tracker/mail.",
                fg=typer.colors.YELLOW,
            )
        if not p.job_fits:
            typer.secho(
                "    CHECK: the email does not name this job, so it may be about another one. Not "
                "applied with --apply; decide in the web UI at /tracker/mail.",
                fg=typer.colors.YELLOW,
            )
        if p.misfiled:
            typer.secho(
                f"    WARNING: {p.kind_label} found in {p.folder_label} folder!",
                fg=typer.colors.YELLOW,
            )
    if apply:
        outcomes = apply_proposals(settings, [p for p in result.proposals if not p.check_first])
        done = sum(1 for o in outcomes if o.done)
        typer.echo(f"Applied {done} update(s).")
    else:
        typer.echo(
            "No statuses changed yet. Re-run with --apply, or scan from the web UI at /tracker/mail."
        )


@tracker_app.command("stage-files")
@handle_errors
def stage_files(
    app_id: int | None = typer.Argument(
        None, help="Application id from `tracker list` (not required with --clean)."
    ),
    lang: str = typer.Option("", "--lang", help="Preferred language suffix when bilingual: de|en."),
    doc: list[str] = typer.Option(
        [], "--doc", help="Substring match for additional documents to stage (repeatable)."
    ),
    all_docs: bool = typer.Option(
        False, "--all-docs", help="Also stage all additional documents from profile / extra folder."
    ),
    dest: Path | None = typer.Option(
        None,
        "--dest",
        help="Workspace-local staging folder (default: .playwright-mcp/upload, or "
        ".playwright-mcp/upload-<profile> after a complete switch).",
    ),
    clean: bool = typer.Option(
        False, "--clean", help="Delete all temporarily staged files and exit."
    ),
    as_json: bool = typer.Option(
        True, "--json/--text", help="Print staged file paths as JSON (default) or text."
    ),
) -> None:
    """Stage an application's PDFs (and optional extra docs) inside the workspace for browser upload."""
    settings = get_settings()
    dest = dest or default_stage_dir(ProfileRegistry(settings.data_dir).own_id)
    if clean:
        removed = clean_staged_files(dest)
        if as_json:
            typer.echo(json.dumps({"cleaned": removed, "staging_dir": str(dest)}))
        else:
            typer.echo(f"Removed {removed} staged file(s) from {dest}.")
        return
    if app_id is None:
        raise ProfileValidationError("Pass an application id, or use --clean.")
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    app = repo.get(app_id)
    if app is None:
        raise ProfileValidationError(f"No application with number {app_id}.")
    run_dir = resolve_run_dir(settings.output_dir, settings.link_dir, app.run_dir)
    if run_dir is None:
        raise ProfileValidationError(
            f"Generated files for #{app_id} ({app.company}) were not found on disk."
        )
    store = ProfileStore(settings.profile_dir)
    docs = list_additional_docs(store.documents_dir, settings.effective_extra_docs_dir)
    staged = stage_upload_files(
        run_dir,
        dest,
        lang=lang,
        docs=docs,
        doc_queries=doc,
        include_all_docs=all_docs,
    )
    if as_json:
        typer.echo(json.dumps(staged, ensure_ascii=False, indent=2))
        return
    typer.echo(f"Staged in {staged['staging_dir']}:")
    typer.echo(f"  CV PDF:     {staged['cv_pdf'] or '-'}")
    typer.echo(f"  Letter PDF: {staged['letter_pdf'] or '-'}")
    if staged["letter_warning"]:
        typer.secho(f"  ! {staged['letter_warning']}", fg=typer.colors.YELLOW)
    extra_list = staged["additional_documents"]
    if isinstance(extra_list, list):
        for item in extra_list:
            if isinstance(item, dict):
                typer.echo(f"  Extra doc:  {item.get('name')} -> {item.get('path')}")
