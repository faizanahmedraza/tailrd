"""Command line interface."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import typer

from tailrd import __version__
from tailrd.backup import backup_name, restore_backup, write_backup
from tailrd.cli_apply import apply
from tailrd.cli_common import handle_errors
from tailrd.cli_job import job_app
from tailrd.cli_profile import profile_app
from tailrd.cli_rag import rag_app
from tailrd.cli_search import search_app
from tailrd.cli_tracker import tracker_app
from tailrd.config import get_settings
from tailrd.doctor import run_checks
from tailrd.errors import ProfileValidationError, TailrdError, format_error_detail_terminal
from tailrd.logging_setup import setup_logging
from tailrd.profile.registry import PIN_ENV

app = typer.Typer(
    help=(
        "Tailrd: local-first job application studio - tailored DE/EN CVs, cover letters, "
        "portal answers, ATS/fit scoring, Gmail tracking, and MCP automation."
    ),
    no_args_is_help=True,
)
app.add_typer(profile_app, name="profile")
app.add_typer(job_app, name="job")
app.add_typer(search_app, name="search")
app.add_typer(tracker_app, name="tracker")
app.add_typer(rag_app, name="rag")
app.command("apply")(apply)


@app.callback()
def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.data_dir / "logs")


@app.command()
def version() -> None:
    """Show the version."""
    typer.echo(__version__)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Bind address. Keep the default for privacy."),
    port: int = typer.Option(8000),
) -> None:
    """Start the web UI."""
    import uvicorn

    from tailrd.api.main import create_app

    os.environ.pop(PIN_ENV, None)  # only agent sessions are fixed; the page switches freely
    if host not in ("127.0.0.1", "localhost", "::1"):
        typer.secho(
            "Warning: binding to a non-local address exposes your profile to the network.",
            fg=typer.colors.YELLOW,
        )
    try:
        uvicorn.run(create_app(), host=host, port=port)
    except TailrdError as exc:
        typer.secho(exc.user_message, fg=typer.colors.RED, err=True)
        if get_settings().is_dev:
            typer.secho(format_error_detail_terminal(exc), fg=typer.colors.YELLOW, err=True)
        raise typer.Exit(1) from exc


@app.command("mcp")
def mcp_command() -> None:
    """Run Tailrd as an MCP server over stdio (for Claude Desktop, Claude Code, Cursor...)."""
    from tailrd.extras import require

    try:
        require("mcp")
    except TailrdError as exc:
        typer.secho(exc.user_message, fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    from tailrd.mcp_server.server import run_stdio
    from tailrd.mcp_server.service import McpContext

    run_stdio(McpContext(get_settings()))


@app.command("graph")
def graph_command() -> None:
    """Print the LangGraph flow and application run as Mermaid diagrams."""
    from tailrd.extras import require

    try:
        require("graph")
    except TailrdError as exc:
        typer.secho(exc.user_message, fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    from tailrd.graph.flow import mermaid

    typer.echo(mermaid())


@app.command()
@handle_errors
def backup(
    target: Path = typer.Argument(..., help="A folder (the file gets a dated name) or a new .zip"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation."),
) -> None:
    """Save profiles, tracker, job folders and settings in one ZIP (no API keys)."""
    settings = get_settings()
    target = target.expanduser()
    if target.is_dir():
        target = target / backup_name(datetime.now())
    inside = target.resolve()
    for folder in (settings.data_dir, settings.output_dir, settings.effective_output_dir):
        if inside.is_relative_to(folder.resolve()):
            raise ProfileValidationError(
                f"Choose a place outside {folder}, best on another drive: a backup next to the "
                "data is lost with it."
            )
    if not yes:
        typer.echo(
            "This saves an unencrypted ZIP with your profiles, tracker, job folders and settings "
            f"(no API keys) to {target}."
        )
        typer.confirm("Create this backup?", abort=True)
    write_backup(settings, target)
    typer.echo(f"Saved {target} ({target.stat().st_size / 1_000_000:.1f} MB).")
    typer.echo("The file is not encrypted and holds personal data. Keep it somewhere safe.")


@app.command()
@handle_errors
def restore(
    file: Path = typer.Argument(..., exists=True, dir_okay=False, help="A Tailrd backup ZIP"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation."),
) -> None:
    """Replace profiles, tracker, unfinished jobs and settings with a backup."""
    if not yes:
        typer.echo(
            "This replaces your profiles, tracker, unfinished jobs and settings. "
            "What you have now is saved as a backup first."
        )
        typer.confirm("Restore this backup?", abort=True)
    with file.open("rb") as fh:
        result = restore_backup(get_settings(), fh, Path(".env"))
    typer.echo(result.message)
    typer.echo("Restart Tailrd if it is open.")


@app.command()
@handle_errors
def doctor() -> None:
    """Check that Python, fonts, the PDF renderer and the LLM settings are ready."""
    checks = run_checks(get_settings())
    for c in checks:
        mark = "OK  " if c.ok else "FAIL"
        typer.echo(f"[{mark}] {c.name}: {c.message}")
    if not all(c.ok for c in checks):
        raise typer.Exit(1)
