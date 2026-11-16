"""Shared CLI helpers."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import ParamSpec, TypeVar

import typer

from tailrd.config import Settings, get_settings
from tailrd.errors import TailrdError, format_error_detail_terminal
from tailrd.llm.base import LlmClient
from tailrd.llm.factory import try_create_client
from tailrd.profile.diff import Change
from tailrd.profile.service import ProfileService
from tailrd.profile.store import ProfileStore

P = ParamSpec("P")
R = TypeVar("R")


def handle_errors(fn: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except TailrdError as exc:
            typer.secho(exc.user_message, fg=typer.colors.RED, err=True)
            if get_settings().is_dev:
                typer.secho(format_error_detail_terminal(exc), fg=typer.colors.YELLOW, err=True)
            raise typer.Exit(1) from exc

    return wrapper


def make_service(settings: Settings | None = None) -> ProfileService:
    settings = settings or get_settings()
    return ProfileService(ProfileStore(settings.profile_dir), settings)


def optional_llm(settings: Settings | None = None) -> LlmClient | None:
    """The configured LLM, or None (with a notice) when it is not usable."""
    settings = settings or get_settings()
    client, reason = try_create_client(settings)
    if reason:
        typer.secho(f"{reason} Continuing without AI.", fg=typer.colors.YELLOW, err=True)
    return client


def _short(value: object, limit: int = 70) -> str:
    text = str(value)
    return text if len(text) <= limit else f"{text[: limit - 3]}..."


def print_changes(changes: list[Change]) -> None:
    for c in changes:
        if c.kind == "added":
            typer.secho(f"+ {c.path}: {_short(c.new)}", fg=typer.colors.GREEN)
        elif c.kind == "removed":
            typer.secho(f"- {c.path}: {_short(c.old)}", fg=typer.colors.RED)
        else:
            typer.secho(f"~ {c.path}: {_short(c.old)} -> {_short(c.new)}", fg=typer.colors.YELLOW)
