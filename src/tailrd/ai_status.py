"""Can the configured AI model be used right now, and if not, what should the user do?"""

from __future__ import annotations

import shutil
from dataclasses import dataclass

from tailrd.config import Settings
from tailrd.errors import ConfigError
from tailrd.llm.ollama import is_ollama_reachable, list_models

OLLAMA_URL = "https://ollama.com/download"


@dataclass(frozen=True)
class AiStatus:
    ready: bool
    provider: str
    local: bool
    headline: str  # one short line
    detail: str = ""  # what to do next, or what is sent where


def _ollama_status(settings: Settings) -> AiStatus:
    if not is_ollama_reachable(settings.llm_base_url):
        if shutil.which("ollama") is None:
            return AiStatus(
                False, "ollama", True, "Ollama is not installed on this computer.",
                "It is a free app that runs AI models on your own computer. Without it, Tailrd uses "
                "its simpler built-in reader. See Settings for how to install it, or choose "
                "another provider.",
            )  # fmt: skip
        return AiStatus(
            False, "ollama", True, "Ollama is installed but not running.",
            "Start the Ollama app (or run ollama serve), then try again. Until then Tailrd uses "
            "its simpler built-in reader.",
        )  # fmt: skip
    try:
        installed = list_models(settings.llm_base_url)
    except Exception:  # the server answered a moment ago; treat any failure as "not usable"
        installed = []
    wanted = sorted({settings.write_model, settings.extract_model})
    missing = [m for m in wanted if m not in installed and f"{m}:latest" not in installed]
    if missing:
        return AiStatus(
            False, "ollama", True, f"Ollama is running, but the model {missing[0]} is missing.",
            f"Run: ollama pull {missing[0]}  (or pick an installed model in Settings).",
        )  # fmt: skip
    return AiStatus(True, "ollama", True, "Runs on this computer.", "Your text never leaves it.")


def ai_status(settings: Settings) -> AiStatus:
    provider = settings.llm_provider
    if provider == "ollama":
        return _ollama_status(settings)
    if provider == "fake":
        return AiStatus(False, provider, True, "No AI model is set up.", "Add one in Settings.")
    try:
        settings.api_key()
    except ConfigError:
        return AiStatus(
            False, provider, False, f"No API key for {provider}.",
            "Add the key in Settings, or switch to another provider.",
        )  # fmt: skip
    local = settings.is_local_provider
    return AiStatus(
        True, provider, local,
        f"Uses {provider} (remote).",
        f"Your CV text without email, phone and street address is sent to {provider}. "
        "Photo and signature are never sent.",
    )  # fmt: skip


@dataclass(frozen=True)
class JobSearchStatus:
    active: bool
    reason: str = ""


def job_search_status(settings: Settings) -> JobSearchStatus:
    """Job search activates only when a remote AI model is ready and the feature is enabled."""
    if not settings.supports_web_search:
        return JobSearchStatus(
            False,
            "Job search requires a remote AI provider (Gemini, OpenAI, or Anthropic). "
            "Local models such as Ollama cannot run live web search.",
        )
    status = ai_status(settings)
    if not status.ready:
        return JobSearchStatus(False, f"{status.headline} {status.detail}".strip())
    if not settings.job_search_enabled:
        return JobSearchStatus(
            False,
            "Job search is turned off. Turn on 'Remote AI job search' in Settings to enable it.",
        )
    return JobSearchStatus(True)
