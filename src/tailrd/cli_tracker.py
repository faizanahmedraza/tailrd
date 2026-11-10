"""`tailrd tracker ...`: see and update your applications."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import get_args

import typer

from tailrd.cli_common import handle_errors
from tailrd.config import get_settings
from tailrd.errors import ProfileValidationError
from tailrd.models.application import Status
from tailrd.tracker.compare import cv_lines, diff_lines
from tailrd.tracker.export import to_csv
from tailrd.tracker.repo import TrackerRepo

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


@tracker_app.command("set")
@handle_errors
def set_status(
    app_id: int = typer.Argument(..., help="Number shown by `tracker list`."),
    status: str = typer.Argument(..., help=f"One of: {', '.join(STATUSES)}."),
    note: str | None = typer.Option(None, "--note", help="Replace the note."),
    follow_up: str | None = typer.Option(None, "--follow-up", help="Reminder date, 2026-11-20."),
) -> None:
    """Change the status (and optionally the note) of one application."""
    repo = TrackerRepo(get_settings().data_dir / "tailrd.db")
    updated = repo.set_status(
        app_id, _check_status(status), date.today(), note, _parse_day(follow_up)
    )
    if updated is None:
        raise ProfileValidationError(f"No application with number {app_id}.")
    typer.echo(f"#{updated.id} is now {updated.status}.")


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
        cv_lines(settings.output_dir, first.run_dir, lang),
        cv_lines(settings.output_dir, second.run_dir, lang),
    ):
        typer.echo(marks[line.kind] + line.text)
