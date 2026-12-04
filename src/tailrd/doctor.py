"""Environment checks behind `tailrd doctor`."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from tailrd.config import Settings
from tailrd.errors import ConfigError
from tailrd.extras import EXTRAS, install_hint, is_installed
from tailrd.llm.ollama import list_models
from tailrd.paths import FONTS_DIR


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    message: str


def _check_python() -> Check:
    ok = sys.version_info >= (3, 11)
    return Check("Python", ok, sys.version.split()[0] + ("" if ok else " (3.11+ required)"))


def _check_fonts() -> Check:
    files = sorted(p.name for p in FONTS_DIR.glob("*.ttf")) if FONTS_DIR.is_dir() else []
    if not files:
        return Check("Fonts", False, f"no .ttf files in {FONTS_DIR}")
    return Check("Fonts", True, f"{len(files)} font files")


def _check_chromium() -> Check:
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            path = Path(pw.chromium.executable_path)
    except (ImportError, PlaywrightError, OSError) as exc:
        return Check("PDF renderer (Chromium)", False, f"unavailable: {type(exc).__name__}")
    if path.exists():
        return Check("PDF renderer (Chromium)", True, "installed")
    return Check(
        "PDF renderer (Chromium)",
        False,
        "not installed. Run: python -m playwright install chromium",
    )


def _check_ollama(settings: Settings, where: str) -> Check:
    name = f"LLM (ollama, {where})"
    try:
        installed = list_models(settings.llm_base_url)
    except httpx.HTTPError:
        return Check(
            name,
            False,
            "Ollama is not reachable. Start it (ollama serve) or check TAILRD_LLM_BASE_URL.",
        )
    wanted = {settings.write_model, settings.extract_model}
    missing = sorted(m for m in wanted if m not in installed and f"{m}:latest" not in installed)
    if missing:
        return Check(
            name, False, f"model not installed: {', '.join(missing)}. Run: ollama pull {missing[0]}"
        )
    return Check(name, True, f"running, models: {', '.join(sorted(wanted))}")


def _check_llm(settings: Settings) -> Check:
    provider = settings.llm_provider
    where = "local" if settings.is_local_provider else "remote"
    if provider == "ollama":
        return _check_ollama(settings, where)
    if provider in ("gemini", "openai", "anthropic"):
        try:
            settings.api_key()
        except ConfigError as exc:
            return Check(f"LLM ({provider}, {where})", False, exc.user_message)
    return Check(
        f"LLM ({provider}, {where})",
        True,
        f"write model: {settings.write_model}, extract model: {settings.extract_model}",
    )


def _check_env(settings: Settings) -> Check:
    mode = "detailed root errors enabled" if settings.is_dev else "minimal errors"
    return Check("Environment", True, f"{settings.app_env} ({mode})")


def _check_extras() -> list[Check]:
    """Optional parts never fail the check; a missing one only says how to add it."""
    checks = []
    for name, extra in EXTRAS.items():
        if is_installed(name):
            checks.append(Check(f"Optional: {name}", True, f"installed ({extra.purpose})"))
        else:
            checks.append(
                Check(
                    f"Optional: {name}",
                    True,
                    f"not installed ({extra.purpose}). Add with: {install_hint(name)}"
                    + (f". {extra.note}" if extra.note else ""),
                )
            )
    return checks


def _check_search(settings: Settings) -> Check:
    from tailrd.rag.embed import embedder_status

    status = embedder_status(settings)
    return Check("Search (RAG)", True, status.mode + (f". {status.hint}" if status.hint else ""))


def _check_engine(settings: Settings) -> Check:
    from tailrd.pipeline import engine_for

    try:
        engine = engine_for(settings)
    except ConfigError as exc:
        return Check("Run engine", False, exc.user_message)
    label = "LangGraph" if engine == "graph" else "classic (install tailrd[graph] for LangGraph)"
    return Check("Run engine", True, label)


CREW_PYTHON = ((3, 10), (3, 14))  # CrewAI supports Python >= 3.10 and < 3.14


def _check_review(settings: Settings, version: tuple[int, int] | None = None) -> Check:
    """Which engine the review panel uses, and whether CrewAI can be installed here at all."""
    from tailrd.review.panel import engine_name

    name = "Review panel"
    try:
        engine = engine_name(settings)
    except ConfigError as exc:
        return Check(name, False, exc.user_message)
    state = "on by default" if settings.review_panel else "off by default (ask per run)"
    if engine == "crew":
        return Check(name, True, f"{state}, runs with CrewAI")
    py = version or sys.version_info[:2]
    low, high = CREW_PYTHON
    if not low <= py < high:
        hint = (
            f"CrewAI cannot be installed on Python {py[0]}.{py[1]} (it supports "
            f"{low[0]}.{low[1]} to {high[0]}.{high[1] - 1}), so the panel uses the built-in engine"
        )
    else:
        hint = (
            "uses the built-in engine. For CrewAI, install tailrd[crew] in a separate "
            "environment: it cannot be installed together with tailrd[mcp]"
        )
    return Check(name, True, f"{state}, {hint}")


def _check_mail(settings: Settings) -> Check:
    if settings.gmail_configured:
        domain = settings.gmail_address.strip().rpartition("@")[2] or "gmail"
        return Check(
            "Gmail sync",
            True,
            f"configured (@{domain}, folders: {settings.mail_folders}, last {settings.mail_scan_days} days)",
        )
    return Check(
        "Gmail sync",
        True,
        "not configured (optional; set TAILRD_GMAIL_ADDRESS and TAILRD_GMAIL_APP_PASSWORD in .env or Settings)",
    )


def run_checks(settings: Settings) -> list[Check]:
    return [
        _check_env(settings),
        _check_python(),
        _check_fonts(),
        _check_chromium(),
        _check_llm(settings),
        _check_search(settings),
        _check_engine(settings),
        _check_review(settings),
        _check_mail(settings),
        *_check_extras(),
    ]
