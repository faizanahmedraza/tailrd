"""Environment checks behind `tailrd doctor`."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from tailrd.config import Settings
from tailrd.errors import ConfigError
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


def run_checks(settings: Settings) -> list[Check]:
    return [
        _check_env(settings),
        _check_python(),
        _check_fonts(),
        _check_chromium(),
        _check_llm(settings),
    ]
