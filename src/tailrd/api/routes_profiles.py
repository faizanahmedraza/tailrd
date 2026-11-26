"""Manage several profiles: switch, add (blank or copy), rename, delete."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from tailrd.api.routes_profile import error_page, redirect, set_flash
from tailrd.config import Settings
from tailrd.errors import TailrdError
from tailrd.profile.registry import ProfileRegistry

router = APIRouter()


def _registry(request: Request) -> ProfileRegistry:
    settings: Settings = request.app.state.settings
    return ProfileRegistry(settings.data_dir)


@router.post("/profiles/switch")
def switch_profile(request: Request, id: str = Form(...), back: str = Form("/profile")) -> Response:
    try:
        info = _registry(request).switch(id)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f'Now using the profile "{info.name}".')
    target = back if back.startswith("/") and not back.startswith("//") else "/profile"
    return redirect(target)


@router.post("/profiles/new")
def new_profile(request: Request, name: str = Form(""), from_copy: str = Form("")) -> Response:
    registry = _registry(request)
    try:
        info = registry.create(name, copy_from=registry.active_id if from_copy else None)
        registry.switch(info.id)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(
        request,
        f'Created "{info.name}"'
        + (" as a copy and switched to it." if from_copy else " and switched to it."),
    )
    return redirect("/profile")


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
        info = _registry(request).delete(id)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f'Deleted the profile "{info.name}" and its files.')
    return redirect("/profile")
