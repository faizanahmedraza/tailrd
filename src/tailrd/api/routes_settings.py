"""Settings page: provider, models and credentials. Stored secret keys are never echoed in HTML."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from datetime import datetime
from typing import IO, get_args

import httpx
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import SecretStr

from tailrd.ai_status import job_search_status
from tailrd.api.routes_profile import error_page, profile_service, redirect, render_page, set_flash
from tailrd.backup import backup_name, create_backup, restore_backup
from tailrd.config import DEFAULT_EXTRACT_MODELS, DEFAULT_WRITE_MODELS, Provider, Settings
from tailrd.errors import ConfigError, ProfileValidationError, TailrdError
from tailrd.llm.ollama import list_models
from tailrd.mail.accounts import own_accounts_value
from tailrd.mail.models import FOLDER_DESCRIPTIONS, FOLDER_LABELS, FOLDER_PRESETS, FOLDERS
from tailrd.output.mirror import (
    count_local_files,
    is_wsl,
    start_background_sync,
    sync_and_clean_output,
)
from tailrd.paths import FONTS_DIR
from tailrd.profile.ocr import ocr_available
from tailrd.profile.registry import ProfileRegistry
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
    request.app.state.ai_seen = None  # Settings always shows the AI model's state as it is now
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
    registry = ProfileRegistry(s.data_dir)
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
        "output_dir": str(s.effective_output_dir),
        "local_output_dir": str(s.output_dir),
        "link_dir": s.link_dir,
        "extra_docs_dir": s.extra_docs_dir,
        "is_wsl": is_wsl(),
        "job_search_enabled": s.job_search_enabled,
        "job_search": job_search_status(s),
        "gmail_address": s.gmail_account[0],
        "gmail_password_set": bool(s.gmail_account[1]),
        "gmail_profile": registry.active(),
        "gmail_own": registry.separate,
        "gmail_configured": s.gmail_configured,
        "mail_scan_days": s.mail_scan_days,
        "mail_folders": [f.strip() for f in s.mail_folders.split(",") if f.strip()],
        "all_mail_folders": FOLDERS,
        "folder_labels": FOLDER_LABELS,
        "folder_descriptions": FOLDER_DESCRIPTIONS,
        "folder_presets": FOLDER_PRESETS,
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
    extra_docs_dir: str = Form(""),
    job_search_enabled: str = Form(""),
    gmail_section: str = Form(""),
    gmail_address: str = Form(""),
    gmail_app_password: str = Form(""),
    mail_scan_days: str = Form(""),
    mail_folders: list[str] = Form(default=[]),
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
        mail_updates: dict[str, str] = {}
        clean_gmail_addr = gmail_address.strip()
        clean_gmail_pw = gmail_app_password.replace(" ", "").strip()
        chosen_mail_days = s.mail_scan_days
        chosen_mail_folders = s.mail_folders
        if gmail_section.strip() or clean_gmail_addr or clean_gmail_pw:
            if clean_gmail_addr and "@" not in clean_gmail_addr:
                raise ProfileValidationError(
                    "Enter a valid Gmail address (for example you@gmail.com)."
                )
            registry = ProfileRegistry(s.data_dir)
            if gmail_section.strip() not in ("", "1", registry.active_id):
                raise ProfileValidationError(
                    "The profile was switched since this page was opened. Open Settings again, so "
                    "that the Gmail account is saved for the right profile. Nothing was changed."
                )
            own_id = registry.own_id
            if own_id:
                mail_updates["TAILRD_GMAIL_ACCOUNTS"] = own_accounts_value(
                    s.own_gmail_accounts
                    | {own_id: (clean_gmail_addr, clean_gmail_pw or s.gmail_account[1])}
                )
            else:
                mail_updates["TAILRD_GMAIL_ADDRESS"] = clean_gmail_addr
            if clean_gmail_pw and not own_id:
                mail_updates["TAILRD_GMAIL_APP_PASSWORD"] = clean_gmail_pw
            if mail_scan_days.strip():
                try:
                    parsed_days = int(mail_scan_days.strip())
                    if 1 <= parsed_days <= 365:
                        chosen_mail_days = parsed_days
                except ValueError:
                    chosen_mail_days = s.mail_scan_days
                mail_updates["TAILRD_MAIL_SCAN_DAYS"] = str(chosen_mail_days)
            picked_folders = [f for f in FOLDERS if f in {x.strip().lower() for x in mail_folders}]
            if picked_folders:
                chosen_mail_folders = ",".join(picked_folders)
                mail_updates["TAILRD_MAIL_FOLDERS"] = chosen_mail_folders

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
            "TAILRD_EXTRA_DOCS_DIR": extra_docs_dir.strip(),
            "TAILRD_JOB_SEARCH_ENABLED": "true" if search_on else "false",
            **key_updates,
            **mail_updates,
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
        s.extra_docs_dir = extra_docs_dir.strip()
        s.job_search_enabled = search_on
        sync_note = ""
        if s.link_dir:
            if count_local_files(s.output_dir, limit=51) > 50:
                start_background_sync(s.link_dir, s.output_dir, db_path=s.data_dir / "tailrd.db")
                sync_note = (
                    f" Syncing existing files from {s.output_dir} to {s.link_dir} in the background "
                    f"(local {s.output_dir} will be cleaned once finished)."
                )
            else:
                synced = sync_and_clean_output(
                    s.link_dir, s.output_dir, db_path=s.data_dir / "tailrd.db"
                )
                if synced.warning:
                    sync_note = f" Note: {synced.warning}"
                elif synced.moved_files:
                    sync_note = (
                        f" Synced {synced.moved_files} file"
                        f"{'' if synced.moved_files == 1 else 's'} from {s.output_dir} to "
                        f"{synced.active_dir} and cleaned {s.output_dir}."
                    )
        if g_key:
            s.gemini_api_key = SecretStr(g_key)
        if o_key:
            s.openai_api_key = SecretStr(o_key)
        if a_key:
            s.anthropic_api_key = SecretStr(a_key)
        if "TAILRD_GMAIL_ADDRESS" in mail_updates:
            s.gmail_address = clean_gmail_addr
        if "TAILRD_GMAIL_ACCOUNTS" in mail_updates:
            s.gmail_accounts = SecretStr(mail_updates["TAILRD_GMAIL_ACCOUNTS"])
        if "TAILRD_GMAIL_APP_PASSWORD" in mail_updates:
            s.gmail_app_password = SecretStr(clean_gmail_pw)
        s.mail_scan_days = chosen_mail_days
        s.mail_folders = chosen_mail_folders
        request.app.state.mail_last_folders = None
        request.app.state.mail_last_days = None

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
        f"Saved to .env and applied ({chosen_provider}, font: {chosen_font}, spacing: {chosen_spacing}, layout: {chosen_layout}).{sync_note} "
        "Restart Tailrd if you also edited .env manually.",
    )
    return redirect("/settings")


def _read_and_close(file: IO[bytes]) -> Iterator[bytes]:
    with file:
        while chunk := file.read(1 << 20):
            yield chunk


@router.get("/settings/backup")
def download_backup(request: Request) -> Response:
    """Everything in one ZIP. The temporary file disappears by itself once it is closed."""
    file = tempfile.TemporaryFile()  # noqa: SIM115 - closed after the last byte is sent
    try:
        create_backup(request.app.state.settings, file)
    except TailrdError as exc:
        file.close()
        return error_page(request, exc, "/settings#set-backup")
    size = file.seek(0, os.SEEK_END)
    file.seek(0)
    return StreamingResponse(
        _read_and_close(file),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{backup_name(datetime.now())}"',
            "Content-Length": str(size),
            "Cache-Control": "no-store",
        },
    )


@router.post("/settings/restore")
def restore(
    request: Request, file: UploadFile | None = File(None), confirm: str = Form("")
) -> Response:
    state = request.app.state
    try:
        if file is None or not file.filename:
            raise ProfileValidationError("Choose a Tailrd backup file.")
        if not confirm:
            raise ProfileValidationError("Tick the box to confirm that your data is replaced.")
        result = restore_backup(state.settings, file.file, state.env_path)
    except TailrdError as exc:
        return error_page(request, exc, "/settings#set-backup")
    # Jobs, imports and Gmail results still open in memory belong to the data before the restore.
    state.jobs.clear()
    state.pending.clear()
    state.mail_pending, state.mail_unmatched = [], []
    state.mail_last_folders = state.mail_last_days = None
    set_flash(request, result.message)
    return redirect("/settings")
