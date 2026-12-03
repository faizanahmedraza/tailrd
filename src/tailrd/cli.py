"""Command line interface."""

from __future__ import annotations

import typer

from tailrd import __version__
from tailrd.cli_apply import apply, demo
from tailrd.cli_job import job_app
from tailrd.cli_profile import profile_app
from tailrd.cli_rag import rag_app
from tailrd.cli_search import search_app
from tailrd.cli_tracker import tracker_app
from tailrd.config import get_settings
from tailrd.doctor import run_checks
from tailrd.errors import TailrdError, format_error_detail_terminal
from tailrd.logging_setup import setup_logging

app = typer.Typer(help="Tailrd: your application, fitted to every job.", no_args_is_help=True)
app.add_typer(profile_app, name="profile")
app.add_typer(job_app, name="job")
app.add_typer(search_app, name="search")
app.add_typer(tracker_app, name="tracker")
app.add_typer(rag_app, name="rag")
app.command("apply")(apply)
app.command("demo")(demo)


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
def doctor() -> None:
    """Check that Python, fonts, the PDF renderer and the LLM settings are ready."""
    checks = run_checks(get_settings())
    for c in checks:
        mark = "OK  " if c.ok else "FAIL"
        typer.echo(f"[{mark}] {c.name}: {c.message}")
    if not all(c.ok for c in checks):
        raise typer.Exit(1)
