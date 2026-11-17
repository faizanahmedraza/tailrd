"""Settings page: provider, models and credentials. Stored secret keys are never echoed in HTML."""

from __future__ import annotations

import shutil
from typing import get_args

import httpx
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import SecretStr

from tailrd.ai_status import job_search_status
from tailrd.api.routes_profile import error_page, profile_service, redirect, render_page, set_flash
from tailrd.config import DEFAULT_EXTRACT_MODELS, DEFAULT_WRITE_MODELS, Provider, Settings
from tailrd.errors import ConfigError, ProfileValidationError, TailrdError
from tailrd.llm.ollama import list_models
from tailrd.output.mirror import is_wsl
from tailrd.paths import FONTS_DIR
from tailrd.profile.ocr import ocr_available
from tailrd.render.fonts import DOC_FONT_CHOICES, FONT_SIZE_CHOICES, LINE_SPACING_CHOICES
from tailrd.settings_store import update_env_file

router = APIRouter()
PROVIDERS: tuple[str, ...] = ("ollama", *(p for p in get_args(Provider) if p != "ollama"))


def _key_status(settings: Settings) -> str:
    try:
        settings.api_key()
    except ConfigError:
        return "missing"
    return "set"


def _provider_key_statuses(s: Settings) -> dict[str, str]:
    return {
        "gemini": "set" if s.gemini_api_key.get_secret_value() else "missing",
        "openai": "set" if s.openai_api_key.get_secret_value() else "missing",
        "anthropic": "set" if s.anthropic_api_key.get_secret_value() else "missing",
    }


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> Response:
    s: Settings = request.app.state.settings
    flash, request.app.state.flash = request.app.state.flash, None
    installed: list[str] = []
    ollama_error = ""
    ollama_installed = shutil.which("ollama") is not None
    if s.llm_provider == "ollama":
        try:
            installed = list_models(s.llm_base_url)
        except httpx.HTTPError:
            if ollama_installed:
                ollama_error = (
                    "Local Ollama service is not running right now. Tailrd will automatically "
                    "use its instant built-in rule engine, or you can start Ollama with: ollama serve"
                )
            else:
                ollama_error = (
                    "Ollama is not installed on this computer — no problem! Tailrd automatically "
                    "uses its built-in offline engine with zero setup, or you can enter a Gemini, "
                    "OpenAI, or Anthropic API key on the right."
                )
    ctx = {
        "installed": installed,
        "ollama_error": ollama_error,
        "ollama_installed": ollama_installed,
        "providers": PROVIDERS,
        "write_model": s.llm_write_model,
        "extract_model": s.llm_extract_model,
        "default_write": DEFAULT_WRITE_MODELS[s.llm_provider],
        "default_extract": DEFAULT_EXTRACT_MODELS[s.llm_provider],
        "all_default_write": DEFAULT_WRITE_MODELS,
        "all_default_extract": DEFAULT_EXTRACT_MODELS,
        "key_status": _key_status(s),
        "key_statuses": _provider_key_statuses(s),
        "proxy_set": bool(s.http_proxy),
        "flash": flash,
        "chosen": s.llm_provider,
        "has_ocr": ocr_available(),
        "font_count": len(list(FONTS_DIR.glob("*.ttf"))) if FONTS_DIR.is_dir() else 0,
        "layouts": request.app.state.registry.list("cv"),
        "doc_fonts": DOC_FONT_CHOICES,
        "line_spacings": LINE_SPACING_CHOICES,
        "font_sizes": FONT_SIZE_CHOICES,
        "chosen_size": s.doc_font_size,
        "chosen_cv_mode": s.cv_mode,
        "chosen_font": s.doc_font,
        "chosen_spacing": s.doc_line_spacing,
        "chosen_layout": s.default_layout or "auto",
        "letter_layouts": request.app.state.registry.list("letter"),
        "chosen_letter_layout": s.default_letter_layout or "auto",
        "data_dir": str(s.data_dir),
        "output_dir": str(s.output_dir),
        "link_dir": s.link_dir,
        "is_wsl": is_wsl(),
        "job_search_enabled": s.job_search_enabled,
        "job_search": job_search_status(s),
    }
    return render_page(request, "settings.html", ctx)


@router.post("/settings")
async def settings_save(
    request: Request,
    provider: str = Form("ollama"),
    write_model: str = Form(""),
    extract_model: str = Form(""),
    gemini_api_key: str = Form(""),
    openai_api_key: str = Form(""),
    anthropic_api_key: str = Form(""),
    doc_font: str = Form("Source Sans 3"),
    doc_line_spacing: str = Form("1.3"),
    doc_font_size: str = Form("0"),
    cv_mode: str = Form("tailored"),
    default_layout: str = Form("auto"),
    default_letter_layout: str = Form("auto"),
    link_dir: str = Form(""),
    job_search_enabled: str = Form(""),
) -> Response:
    try:
        if provider not in PROVIDERS:
            raise ProfileValidationError("Choose one of the listed providers.")

        valid_fonts = {f[0] for f in DOC_FONT_CHOICES}
        chosen_font = doc_font.strip() if doc_font.strip() in valid_fonts else "Source Sans 3"
        try:
            chosen_spacing = float(doc_line_spacing.strip())
            if not (1.0 <= chosen_spacing <= 2.0):
                chosen_spacing = 1.3
        except ValueError:
            chosen_spacing = 1.3
        try:
            chosen_size = float(doc_font_size.strip() or "0")
            if chosen_size and not 8 <= chosen_size <= 14:
                chosen_size = 0.0
        except ValueError:
            chosen_size = 0.0

        chosen_mode = cv_mode if cv_mode in ("tailored", "strict") else "tailored"
        valid_layouts = {"auto", *(m.id for m in request.app.state.registry.list("cv"))}
        chosen_layout = (
            default_layout.strip() if default_layout.strip() in valid_layouts else "auto"
        )

        chosen_provider = provider
        valid_letters = {"auto", *(m.id for m in request.app.state.registry.list("letter"))}
        chosen_letter = (
            default_letter_layout.strip()
            if default_letter_layout.strip() in valid_letters
            else "auto"
        )
        key_updates: dict[str, str] = {}
        g_key = gemini_api_key.strip()
        o_key = openai_api_key.strip()
        a_key = anthropic_api_key.strip()

        s: Settings = request.app.state.settings
        prev_provider = s.llm_provider

        # If credentials are provided, save them and auto-select the matching provider by default.
        if g_key:
            key_updates["GEMINI_API_KEY"] = g_key
            if chosen_provider in ("ollama", prev_provider):
                chosen_provider = "gemini"
        if o_key:
            key_updates["OPENAI_API_KEY"] = o_key
            if chosen_provider in ("ollama", prev_provider):
                chosen_provider = "openai"
        if a_key:
            key_updates["ANTHROPIC_API_KEY"] = a_key
            if chosen_provider in ("ollama", prev_provider):
                chosen_provider = "anthropic"

        search_on = bool(job_search_enabled.strip())
        env_updates = {
            "TAILRD_LLM_PROVIDER": chosen_provider,
            "TAILRD_LLM_WRITE_MODEL": write_model.strip(),
            "TAILRD_LLM_EXTRACT_MODEL": extract_model.strip(),
            "TAILRD_DOC_FONT": chosen_font,
            "TAILRD_DOC_LINE_SPACING": str(chosen_spacing),
            "TAILRD_DOC_FONT_SIZE": f"{chosen_size:g}",
            "TAILRD_CV_MODE": chosen_mode,
            "TAILRD_DEFAULT_LAYOUT": chosen_layout,
            "TAILRD_DEFAULT_LETTER_LAYOUT": chosen_letter,
            "TAILRD_LINK_DIR": link_dir.strip(),
            "TAILRD_JOB_SEARCH_ENABLED": "true" if search_on else "false",
            **key_updates,
        }
        update_env_file(request.app.state.env_path, env_updates)

        # Apply changes immediately to the running app instance as well.
        s.llm_provider = chosen_provider  # type: ignore[assignment]
        s.llm_write_model = write_model.strip()
        s.llm_extract_model = extract_model.strip()
        s.doc_font = chosen_font
        s.doc_line_spacing = chosen_spacing
        s.doc_font_size = chosen_size
        s.cv_mode = chosen_mode  # type: ignore[assignment]
        s.default_layout = chosen_layout
        s.default_letter_layout = chosen_letter
        s.link_dir = link_dir.strip()
        s.job_search_enabled = search_on
        if g_key:
            s.gemini_api_key = SecretStr(g_key)
        if o_key:
            s.openai_api_key = SecretStr(o_key)
        if a_key:
            s.anthropic_api_key = SecretStr(a_key)

        # Also sync preferred_layout into saved profile preferences if a profile exists.
        store = profile_service(request).store
        prof = store.load()
        if prof is not None:
            prof.preferences.preferred_layout = None if chosen_layout == "auto" else chosen_layout
            store.save(prof)
    except TailrdError as exc:
        return error_page(request, exc, "/settings")
    set_flash(
        request,
        f"Saved to .env and applied ({chosen_provider}, font: {chosen_font}, spacing: {chosen_spacing}, layout: {chosen_layout}). "
        "Restart Tailrd if you also edited .env manually.",
    )
    return redirect("/settings")
