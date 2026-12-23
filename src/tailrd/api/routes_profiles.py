"""Manage several profiles: switch, add (blank or copy), rename, delete."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from tailrd.api.routes_profile import error_page, redirect, render_page, set_flash
from tailrd.config import Settings
from tailrd.errors import TailrdError
from tailrd.mail.accounts import delete_with_account
from tailrd.profile.registry import ProfileRegistry

router = APIRouter()


def _registry(request: Request) -> ProfileRegistry:
    settings: Settings = request.app.state.settings
    return ProfileRegistry(settings.data_dir)


def _safe_back(back: str) -> str:
    local = back.startswith("/") and not back.startswith(("//", "/\\", "/profiles/"))
    return back if local else "/profile"


def choice_url(profile_id: str, back: str = "/profile") -> str:
    """The page that asks for a complete switch or the profile only."""
    return "/profiles/switch?" + urlencode({"id": profile_id, "back": back})


@router.get("/profiles/switch")
def switch_choice(request: Request, id: str = "", back: str = "/profile") -> Response:
    registry = _registry(request)
    try:
        info = registry.get(id)
    except TailrdError as exc:
        return error_page(request, exc)
    flash, request.app.state.flash = request.app.state.flash, None
    ctx = {"flash": flash, "target": info, "back": _safe_back(back), "separate": registry.separate}
    return render_page(request, "profile_switch.html", ctx)


@router.post("/profiles/switch")
def switch_profile(
    request: Request,
    id: str = Form(...),
    back: str = Form("/profile"),
    mode: Literal["", "complete", "profile_only"] = Form(""),
) -> Response:
    registry = _registry(request)
    back = _safe_back(back)
    try:
        info = registry.get(id)
        if not mode:
            return redirect(choice_url(info.id, back))
        registry.switch(info.id, separate=mode == "complete")
    except TailrdError as exc:
        return error_page(request, exc)
    if mode == "complete":
        text = f'Now using the profile "{info.name}" with its own applications and answers.'
        if back.startswith("/jobs/") and back != "/jobs/new":
            back = "/"  # that job belongs to the profile just left
    else:
        text = f'Now using the profile "{info.name}". Applications are shared by all profiles.'
    set_flash(request, text)
    return redirect(back)


@router.post("/profiles/new")
def new_profile(request: Request, name: str = Form(""), from_copy: str = Form("")) -> Response:
    registry = _registry(request)
    try:
        info = registry.create(name, copy_from=registry.active_id if from_copy else None)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f'Created "{info.name}"' + (" as a copy." if from_copy else "."))
    return redirect(choice_url(info.id))


@router.post("/profiles/rename")
def rename_profile(request: Request, id: str = Form(...), name: str = Form("")) -> Response:
    try:
        info = _registry(request).rename(id, name)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f'Renamed to "{info.name}".')
    return redirect("/profile")


@router.post("/profiles/delete")
def delete_profile(request: Request, id: str = Form(...)) -> Response:
    try:
        info = delete_with_account(request.app.state.settings, request.app.state.env_path, id)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f'Deleted the profile "{info.name}" and its files.')
    return redirect("/profile")
