"""Optional AI integrations installed as pip extras (see Architecture.md, section 15)."""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass

from tailrd.errors import ConfigError


@dataclass(frozen=True)
class Extra:
    name: str
    modules: tuple[str, ...]  # every module must be importable for the extra to count as installed
    purpose: str
    note: str = ""  # shown with the install hint


EXTRAS: dict[str, Extra] = {
    e.name: e
    for e in (
        Extra("mcp", ("mcp",), "use Tailrd from MCP clients such as Claude Desktop"),
        Extra("rag", ("sqlite_vec",), "meaning-based search over your own facts (with Ollama)"),
        Extra(
            "graph",
            ("langgraph", "langgraph.checkpoint.sqlite"),
            "resumable application flow (LangGraph)",
        ),
        Extra(
            "crew",
            ("crewai",),
            "optional AI review panel (CrewAI)",
            "CrewAI cannot be installed together with tailrd[mcp]; use a separate environment",
        ),
    )
}


def install_hint(name: str) -> str:
    return f'pip install -e ".[{name}]"'


def _importable(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):  # a missing parent package raises instead of returning None
        return False


def is_installed(name: str) -> bool:
    return all(_importable(m) for m in EXTRAS[name].modules)


def require(name: str) -> None:
    """Raise a clear error when a feature needs an extra that is not installed."""
    if name not in EXTRAS:
        raise ValueError(f"unknown extra: {name}")
    if not is_installed(name):
        extra = EXTRAS[name]
        raise ConfigError(
            f"This feature ({extra.purpose}) needs an optional part of Tailrd. "
            f"Install it with: {install_hint(name)}",
            detail=f"extra '{name}' missing modules: {', '.join(extra.modules)}",
        )
