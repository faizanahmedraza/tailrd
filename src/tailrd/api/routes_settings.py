"""Settings page: provider, models and key status. Keys are never shown or edited here."""

from __future__ import annotations

from typing import get_args

import httpx
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from tailrd.api.routes_profile import error_page, redirect, render_page, set_flash
from tailrd.config import DEFAULT_EXTRACT_MODELS, DEFAULT_WRITE_MODELS, Provider
from tailrd.errors import ConfigError, ProfileValidationError, TailrdError
from tailrd.llm.ollama import list_models
from tailrd.settings_store import update_env_file

router = APIRouter()
PROVIDERS: tuple[str, ...] = get_args(Provider)


def _key_status(request: Request) -> str:
    try:
        request.app.state.settings.api_key()
    except ConfigError:
        return "missing"
    return "set"


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> Response:
    s = request.app.state.settings
    flash, request.app.state.flash = request.app.state.flash, None
    installed: list[str] = []
    ollama_error = ""
    if s.llm_provider == "ollama":
        try:
            installed = list_models(s.llm_base_url)
        except httpx.HTTPError:
            ollama_error = "Ollama is not reachable. Start it with: ollama serve"
    ctx = {
        "installed": installed,
        "ollama_error": ollama_error,
        "providers": PROVIDERS,
        "write_model": s.llm_write_model,
        "extract_model": s.llm_extract_model,
        "default_write": DEFAULT_WRITE_MODELS[s.llm_provider],
        "default_extract": DEFAULT_EXTRACT_MODELS[s.llm_provider],
        "key_status": _key_status(request),
        "proxy_set": bool(s.http_proxy),
        "flash": flash,
        "chosen": s.llm_provider,
    }
    return render_page(request, "settings.html", ctx)


@router.post("/settings")
async def settings_save(
    request: Request,
    provider: str = Form(...),
    write_model: str = Form(""),
    extract_model: str = Form(""),
) -> Response:
    try:
        if provider not in PROVIDERS:
            raise ProfileValidationError("Choose one of the listed providers.")
        update_env_file(
            request.app.state.env_path,
            {
                "TAILRD_LLM_PROVIDER": provider,
                "TAILRD_LLM_WRITE_MODEL": write_model.strip(),
                "TAILRD_LLM_EXTRACT_MODEL": extract_model.strip(),
            },
        )
    except TailrdError as exc:
        return error_page(request, exc, "/settings")
    set_flash(
        request,
        "Saved to .env. Restart Tailrd (stop it and run tailrd serve) to use the new settings.",
    )
    return redirect("/settings")
