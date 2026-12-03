"""`tailrd rag ...`: the local search index (status, rebuild, evaluation)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import typer

from tailrd.cli_common import handle_errors
from tailrd.config import get_settings
from tailrd.errors import ProfileValidationError
from tailrd.profile.store import ProfileStore
from tailrd.rag.embed import embedder_for, embedder_status
from tailrd.rag.eval import TARGET_RECALL, mean_recall, run_eval
from tailrd.rag.evidence import budget_for
from tailrd.rag.retriever import open_retriever

rag_app = typer.Typer(
    help="Local search over your own facts, answers and applications.", no_args_is_help=True
)


@rag_app.command("status")
@handle_errors
def status() -> None:
    """Show the search mode, the fact budget and the index size."""
    settings = get_settings()
    mode = embedder_status(settings)
    budget = budget_for(settings)
    typer.echo(f"Search:  {mode.mode}" + (f" ({mode.hint})" if mode.hint else ""))
    typer.echo(
        "Budget:  "
        + (
            f"{budget} characters of facts per request"
            if budget
            else "no limit (every fact is sent)"
        )
    )
    index = ProfileStore(settings.profile_dir).index_path
    typer.echo(f"Index:   {index if index.exists() else 'not built yet'}")


@rag_app.command("rebuild")
@handle_errors
def rebuild() -> None:
    """Rebuild the index of the active profile from scratch."""
    settings = get_settings()
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    store.index_path.unlink(missing_ok=True)
    _retriever, warnings = open_retriever(settings, profile, store)
    for w in warnings:
        typer.secho(f"! {w}", fg=typer.colors.YELLOW)
    typer.echo(f"Index rebuilt: {store.index_path}")


@rag_app.command("eval")
@handle_errors
def evaluate(
    keywords_only: bool = typer.Option(False, "--keywords-only", help="Do not use embeddings."),
) -> None:
    """Measure whether the facts a job needs survive a tight budget (bundled made-up data)."""
    settings = get_settings()
    embedder = None if keywords_only else embedder_for(settings)
    typer.echo(
        f"Mode: {'keywords + meaning (' + embedder.name + ')' if embedder else 'keywords only'}"
    )
    with tempfile.TemporaryDirectory() as tmp:
        results = run_eval(Path(tmp), embedder)
    for r in results:
        missed = f"  missed: {', '.join(r.missed)}" if r.missed else ""
        typer.echo(
            f"{r.name:<18} recall {r.recall:.2f}  budget {r.budget}  dropped {len(r.omitted)}{missed}"
        )
    score = mean_recall(results)
    typer.echo(f"Mean recall: {score:.2f} (target {TARGET_RECALL:.2f})")
    if score < TARGET_RECALL:
        raise typer.Exit(1)
