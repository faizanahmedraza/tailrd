"""Application tracker page."""

from __future__ import annotations

from datetime import date
from typing import get_args

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from tailrd.api.routes_profile import error_page, redirect, render_page, set_flash
from tailrd.errors import ProfileValidationError, TailrdError
from tailrd.models.application import Status
from tailrd.tracker.compare import cv_lines, diff_lines
from tailrd.tracker.export import to_csv
from tailrd.tracker.repo import TrackerRepo

router = APIRouter()
STATUSES: tuple[str, ...] = get_args(Status)


def _repo(request: Request) -> TrackerRepo:
    return TrackerRepo(request.app.state.settings.data_dir / "tailrd.db")


@router.get("/tracker", response_class=HTMLResponse)
async def tracker_page(request: Request, status: str = "") -> Response:
    chosen: Status | None = status if status in STATUSES else None  # type: ignore[assignment]
    flash, request.app.state.flash = request.app.state.flash, None
    ctx = {
        "rows": _repo(request).list_all(chosen),
        "all_rows": _repo(request).list_all(),
        "due": _repo(request).due(date.today()),
        "statuses": STATUSES,
        "chosen": chosen or "",
        "flash": flash,
    }
    return render_page(request, "tracker.html", ctx)


@router.get("/tracker/export.csv")
async def tracker_export(request: Request) -> Response:
    return Response(
        to_csv(_repo(request).list_all()),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tailrd-applications.csv"'},
    )


@router.get("/tracker/compare", response_class=HTMLResponse)
async def tracker_compare(request: Request, a: int, b: int, lang: str = "") -> Response:
    repo = _repo(request)
    first, second = repo.get(a), repo.get(b)
    try:
        if first is None or second is None:
            raise ProfileValidationError("One of these applications does not exist.")
        out = request.app.state.settings.output_dir
        lines = diff_lines(
            cv_lines(out, first.run_dir, lang or None), cv_lines(out, second.run_dir, lang or None)
        )
    except TailrdError as exc:
        return error_page(request, exc, "/tracker")
    ctx = {"first": first, "second": second, "lines": lines, "lang": lang}
    return render_page(request, "tracker_compare.html", ctx)


@router.post("/tracker/{app_id}")
async def tracker_update(
    request: Request,
    app_id: int,
    status: str = Form(...),
    notes: str = Form(""),
    follow_up: str = Form(""),
) -> Response:
    try:
        follow_up_on = date.fromisoformat(follow_up) if follow_up.strip() else None
    except ValueError:
        return error_page(
            request,
            ProfileValidationError("The reminder date must look like 2026-11-20."),
            "/tracker",
        )
    if status not in STATUSES:
        return error_page(
            request, ProfileValidationError("Choose one of the listed statuses."), "/tracker"
        )
    updated = _repo(
        request
    ).set_status(
        app_id,
        status,  # type: ignore[arg-type]
        date.today(),
        notes.strip()[:2000],
        follow_up_on,
    )
    if updated is None:
        return error_page(
            request, ProfileValidationError("That application does not exist."), "/tracker"
        )
    set_flash(request, f"Saved: {updated.company}, {updated.role} is now {updated.status}.")
    return redirect("/tracker")
