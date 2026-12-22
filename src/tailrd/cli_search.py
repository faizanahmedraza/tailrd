"""`tailrd search ...`: manage search preferences and find verified job postings."""

from __future__ import annotations

from typing import get_args

import typer

from tailrd.cli_common import handle_errors
from tailrd.config import get_settings
from tailrd.errors import ProfileValidationError
from tailrd.profile.registry import ProfileRegistry
from tailrd.search.models import CompanySize, CompanyType, RemotePreference, SearchPreferences
from tailrd.search.service import ensure_job_search_ready, run_job_search
from tailrd.search.store import SearchPreferencesStore
from tailrd.tracker.repo import TrackerRepo

search_app = typer.Typer(
    help="Search the web for verified job postings (remote AI model only).",
    no_args_is_help=True,
)


def _store() -> SearchPreferencesStore:
    return SearchPreferencesStore(ProfileRegistry(get_settings().data_dir).search_prefs_path())


@search_app.command("prefs")
@handle_errors
def list_prefs() -> None:
    """Show saved job search preference sets."""
    data = _store().load_all()
    if not data.profiles:
        typer.echo("No saved job search preferences yet.")
        return
    for p in data.profiles:
        mark = "*" if p.name.casefold() == data.active_name.casefold() else " "
        roles = ", ".join(p.roles or p.keywords) or "-"
        locs = ", ".join(p.locations) or "any"
        typer.echo(f"{mark} {p.name}: roles=[{roles}] | locations=[{locs}] | remote={p.remote}")


@search_app.command("save")
@handle_errors
def save_prefs(
    name: str = typer.Option("Default", "--name", help="Name for this preference set."),
    role: list[str] = typer.Option([], "--role", help="Desired job role (repeatable)."),
    keyword: list[str] = typer.Option([], "--keyword", help="Keyword/skill (repeatable)."),
    location: list[str] = typer.Option([], "--location", help="Location (repeatable)."),
    remote_location: list[str] = typer.Option(
        [],
        "--remote-location",
        help="Additional regions where remote-only jobs match (e.g. EU, USA).",
    ),
    remote: RemotePreference = typer.Option(
        "any", "--remote", help="any | remote | hybrid | onsite"
    ),
    days: int | None = typer.Option(30, "--days", help="Posted within N days."),
    exclude_company: list[str] = typer.Option([], "--exclude-company"),
    exclude_keyword: list[str] = typer.Option([], "--exclude-keyword"),
    max_results: int = typer.Option(15, "--max", help="Maximum verified results (1-50)."),
    no_boards: bool = typer.Option(False, "--no-boards", help="Skip keyless public job boards."),
    no_company_sites: bool = typer.Option(
        False, "--no-company-sites", help="Skip the direct search of company career websites."
    ),
    company_size: list[str] = typer.Option(
        [], "--company-size", help="small | medium | large (repeatable; none means any size)."
    ),
    company_type: list[str] = typer.Option(
        [],
        "--company-type",
        help="startup | scaleup | sme | enterprise | agency | public-research (repeatable).",
    ),
) -> None:
    """Save a job search preference set."""
    if not (role or keyword):
        raise ProfileValidationError("Pass at least one --role or --keyword.")
    valid_sizes: tuple[str, ...] = get_args(CompanySize)
    sizes: list[CompanySize] = []
    for raw in company_size:
        val = raw.strip().lower()
        if val not in valid_sizes:
            raise ProfileValidationError(f"Company size must be one of: {', '.join(valid_sizes)}.")
        if val not in sizes:
            sizes.append(val)  # type: ignore[arg-type]
    valid_types: tuple[str, ...] = get_args(CompanyType)
    types: list[CompanyType] = []
    for raw in company_type:
        val = raw.strip().lower()
        if val not in valid_types:
            raise ProfileValidationError(f"Company type must be one of: {', '.join(valid_types)}.")
        if val not in types:
            types.append(val)  # type: ignore[arg-type]
    prefs = SearchPreferences(
        name=name,
        roles=role,
        keywords=keyword,
        locations=location,
        remote_locations=remote_location,
        remote=remote,
        posted_within_days=days,
        exclude_companies=exclude_company,
        exclude_keywords=exclude_keyword,
        max_results=max(1, min(50, max_results)),
        include_job_boards=not no_boards,
        include_company_sites=not no_company_sites,
        company_sizes=sizes,
        company_types=types,
    )
    _store().save(prefs)
    typer.echo(f"Saved job search preferences '{prefs.name}'.")


@search_app.command("run")
@handle_errors
def run_search(
    name: str | None = typer.Option(None, "--name", help="Saved preference set name."),
    role: list[str] = typer.Option([], "--role", help="Override role (repeatable)."),
    keyword: list[str] = typer.Option([], "--keyword", help="Override keyword (repeatable)."),
    location: list[str] = typer.Option([], "--location", help="Override location (repeatable)."),
    as_json: bool = typer.Option(False, "--json", help="Print results as JSON."),
) -> None:
    """Run a job search using a remote AI model and verify each posting link."""
    settings = get_settings()
    ensure_job_search_ready(settings)

    if role or keyword:
        prefs = SearchPreferences(
            name=name or "CLI", roles=role, keywords=keyword, locations=location
        )
    else:
        loaded = _store().get(name)
        if loaded is None:
            raise ProfileValidationError(
                "No saved search preferences found. Run `tailrd search save --role ...` "
                "or pass --role."
            )
        prefs = loaded

    run = run_job_search(prefs, settings, tracker_repo=TrackerRepo(settings.data_dir / "tailrd.db"))
    if as_json:
        typer.echo(run.model_dump_json(indent=2))
        return

    for warn in run.warnings:
        typer.secho(f"! {warn}", fg=typer.colors.YELLOW, err=True)

    if not run.results:
        typer.echo("No verified matching jobs found.")
        return

    for job in run.results:
        posted = job.posted_date.isoformat() if job.posted_date else "-"
        loc = job.location or (job.remote or "-")
        typer.echo(
            f"[{job.verification}] {job.company} | {job.role_title} | {loc} | "
            f"posted: {posted} | {job.url}"
        )
