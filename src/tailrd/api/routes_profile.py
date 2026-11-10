"""Profile pages: view, import with review, edit, add, delete, wipe."""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tailrd.api.profile_view import (
    ADD_SPECS,
    build_item,
    build_sections,
    date_to_json,
    is_date_path,
)
from tailrd.errors import ProfileValidationError, TailrdError
from tailrd.llm.base import LlmClient
from tailrd.llm.factory import try_create_client
from tailrd.models.profile import Profile
from tailrd.profile.diff import Change
from tailrd.profile.edit import add_item, delete_value, get_value, set_value
from tailrd.profile.service import ProfileService

router = APIRouter()


@dataclass
class PendingImport:
    profile: Profile
    warnings: list[str]
    source: str


def profile_service(request: Request) -> ProfileService:
    service: ProfileService = request.app.state.profile_service
    return service


def _llm(request: Request) -> LlmClient | None:
    override: LlmClient | None = getattr(request.app.state, "llm", None)
    if override is not None:
        return override
    client, _reason = try_create_client(request.app.state.settings)
    return client


def render_page(request: Request, name: str, ctx: dict[str, Any], status: int = 200) -> Response:
    response: Response = request.app.state.templates.TemplateResponse(
        request, name, ctx, status_code=status
    )
    return response


def error_page(request: Request, exc: TailrdError, back: str = "/profile") -> Response:
    return render_page(request, "error.html", {"message": exc.user_message, "back": back}, 400)


def set_flash(request: Request, text: str) -> None:
    request.app.state.flash = text


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


@router.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request) -> Response:
    service = profile_service(request)
    try:
        profile = service.store.load()
    except TailrdError as exc:
        return error_page(request, exc, "/")
    flash = getattr(request.app.state, "flash", None)
    request.app.state.flash = None
    settings = request.app.state.settings
    ctx = {
        "profile": profile,
        "sections": build_sections(profile) if profile else [],
        "flash": flash,
        "provider": settings.llm_provider,
        "is_local": settings.is_local_provider,
        "can_wipe": service.store.dir.exists(),
    }
    return render_page(request, "profile.html", ctx)


@router.post("/profile/import")
async def import_profile(
    request: Request,
    file: UploadFile | None = File(None),
    text: str = Form(""),
    use_ai: str = Form(""),
    ocr: str = Form(""),
) -> Response:
    service = profile_service(request)
    llm = _llm(request) if use_ai else None
    try:
        if file is not None and file.filename:
            data = await file.read(service.settings.max_cv_upload_bytes + 1)
            result = service.parse_upload(data, file.filename, llm, ocr=bool(ocr))
        elif text.strip():
            result = service.parse_pasted(text, llm)
        else:
            raise ProfileValidationError("Choose a CV file or paste its text.")
    except TailrdError as exc:
        return error_page(request, exc)
    pid = secrets.token_urlsafe(8)
    pending: dict[str, PendingImport] = request.app.state.pending
    pending[pid] = PendingImport(result.profile, result.warnings, result.source)
    return redirect(f"/profile/review/{pid}")


@router.get("/profile/review/{pid}", response_class=HTMLResponse)
async def review_page(request: Request, pid: str) -> Response:
    pending: PendingImport | None = request.app.state.pending.get(pid)
    if pending is None:
        return redirect("/profile")
    existing = profile_service(request).store.exists()
    changes: list[Change] = [
        c for c in profile_service(request).propose(pending.profile) if not c.path.endswith(".id")
    ]
    return render_page(
        request,
        "review.html",
        {
            "pid": pid,
            "pending": pending,
            "changes": changes,
            "existing": existing,
            "sections": [] if existing else build_sections(pending.profile),
        },
    )


@router.post("/profile/review/{pid}")
async def review_decision(request: Request, pid: str, action: str = Form(...)) -> Response:
    pending: PendingImport | None = request.app.state.pending.pop(pid, None)
    if pending is None:
        return redirect("/profile")
    if action != "confirm":
        set_flash(request, "Import cancelled. Nothing was changed.")
        return redirect("/profile")
    try:
        changes = profile_service(request).commit(pending.profile, confirm=True)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f"Profile saved ({len(changes)} changes).")
    return redirect("/profile")


@router.get("/profile/edit", response_class=HTMLResponse)
async def edit_page(request: Request, path: str) -> Response:
    profile = profile_service(request).store.load()
    if profile is None:
        return redirect("/profile")
    try:
        current = get_value(profile, path)
    except TailrdError as exc:
        return error_page(request, exc)
    ctx: dict[str, Any] = {"path": path, "is_date": is_date_path(path), "error": None}
    if ctx["is_date"]:
        d = current if isinstance(current, dict) else {}
        ctx.update(year=d.get("year", ""), month=d.get("month") or "")
    else:
        ctx["value"] = (
            ""
            if current is None
            else (", ".join(map(str, current)) if isinstance(current, list) else str(current))
        )
        ctx["multiline"] = path.endswith((".text", "summary", "description"))
    return render_page(request, "edit_field.html", ctx)


@router.post("/profile/edit")
async def edit_submit(
    request: Request,
    path: str = Form(...),
    value: str = Form(""),
    year: str = Form(""),
    month: str = Form(""),
) -> Response:
    service = profile_service(request)
    profile = service.store.load()
    if profile is None:
        return redirect("/profile")
    is_date = is_date_path(path)
    try:
        new_value = date_to_json(year, month) if is_date else _list_aware(profile, path, value)
        updated = set_value(profile, path, new_value)
        changes = service.commit(updated, confirm=True)
    except TailrdError as exc:
        ctx = {"path": path, "is_date": is_date, "value": value, "year": year, "month": month,
               "multiline": False, "error": exc.user_message}  # fmt: skip
        return render_page(request, "edit_field.html", ctx, 422)
    set_flash(request, f"Saved {path}." if changes else "No change.")
    return redirect("/profile")


def _list_aware(profile: Profile, path: str, value: str) -> str:
    """Text lists are typed as comma separated text in the form."""
    if isinstance(get_value(profile, path), list):
        return json.dumps([v.strip() for v in value.split(",") if v.strip()])
    return value


@router.post("/profile/delete")
async def delete_item(request: Request, path: str = Form(...)) -> Response:
    service = profile_service(request)
    profile = service.store.load()
    if profile is None:
        return redirect("/profile")
    try:
        service.commit(delete_value(profile, path), confirm=True)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f"Deleted {path}.")
    return redirect("/profile")


@router.get("/profile/add/{list_path:path}", response_class=HTMLResponse)
async def add_page(request: Request, list_path: str) -> Response:
    spec = ADD_SPECS.get(list_path)
    if spec is None:
        return error_page(request, ProfileValidationError("You cannot add items here."))
    return render_page(
        request,
        "add_item.html",
        {"spec": spec, "list_path": list_path, "values": {}, "error": None},
    )


@router.post("/profile/add/{list_path:path}")
async def add_submit(request: Request, list_path: str) -> Response:
    service = profile_service(request)
    spec = ADD_SPECS.get(list_path)
    if spec is None:
        return error_page(request, ProfileValidationError("You cannot add items here."))
    form = {k: str(v) for k, v in (await request.form()).items()}
    profile = service.store.load() or Profile()
    try:
        item = build_item(list_path, form)
        service.commit(add_item(profile, list_path, item), confirm=True)
    except TailrdError as exc:
        return render_page(
            request,
            "add_item.html",
            {"spec": spec, "list_path": list_path, "values": form, "error": exc.user_message},
            422,
        )
    set_flash(request, "Added.")
    return redirect("/profile")


@router.post("/profile/wipe")
async def wipe(request: Request, confirm: str = Form("")) -> Response:
    if confirm.strip() != "DELETE":
        return error_page(
            request, ProfileValidationError("Type DELETE to confirm wiping your profile.")
        )
    profile_service(request).store.wipe(confirm=True)
    set_flash(request, "Your profile was deleted.")
    return redirect("/profile")
