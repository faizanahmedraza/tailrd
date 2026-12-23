"""Gmail review page: scan the chosen Gmail folders for employer replies and update the tracker."""

from __future__ import annotations

from typing import get_args

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from tailrd.api.routes_profile import error_page, redirect, render_page, set_flash
from tailrd.config import Settings
from tailrd.errors import TailrdError
from tailrd.mail.models import (
    FOLDER_DESCRIPTIONS,
    FOLDER_LABELS,
    FOLDER_PRESETS,
    FOLDERS,
    Proposal,
)
from tailrd.mail.service import apply_proposals, folders_from, scan, with_apps
from tailrd.models.application import Status
from tailrd.profile.registry import ProfileRegistry
from tailrd.settings_store import update_env_file
from tailrd.tracker.repo import TrackerRepo

router = APIRouter()
STATUSES: tuple[str, ...] = get_args(Status)
PROPOSABLE_STATUSES: tuple[str, ...] = ("applied", "interview", "offer", "rejected")


def _mail_owner(request: Request) -> str:
    registry = ProfileRegistry(request.app.state.settings.data_dir)
    return registry.active_id if registry.separate else ""


def drop_other_profiles_mail(request: Request) -> None:
    """After a complete switch, forget what the last check found in the other profile's mailbox."""
    state = request.app.state
    if state.mail_owner != _mail_owner(request):
        state.mail_owner = _mail_owner(request)
        state.mail_pending, state.mail_unmatched = [], []


def _live_pending(request: Request) -> list[Proposal]:
    drop_other_profiles_mail(request)
    repo = TrackerRepo(request.app.state.settings.data_dir / "tailrd.db")
    live = with_apps(request.app.state.mail_pending, repo)
    request.app.state.mail_pending = live
    return live


@router.get("/tracker/mail", response_class=HTMLResponse)
async def tracker_mail_page(request: Request) -> Response:
    s: Settings = request.app.state.settings
    flash, request.app.state.flash = request.app.state.flash, None
    pending = _live_pending(request)
    default_folders = [f.strip() for f in s.mail_folders.split(",") if f.strip()]
    selected_folders = request.app.state.mail_last_folders or default_folders
    scan_days = request.app.state.mail_last_days or s.mail_scan_days
    ctx = {
        "configured": s.gmail_configured or request.app.state.mail_source is not None,
        "gmail_address": s.gmail_account[0],
        "pending": pending,
        "misfiled_count": sum(1 for p in pending if p.misfiled),
        "unmatched": request.app.state.mail_unmatched,
        "folders": FOLDERS,
        "folder_labels": FOLDER_LABELS,
        "folder_descriptions": FOLDER_DESCRIPTIONS,
        "folder_presets": FOLDER_PRESETS,
        "selected_folders": selected_folders,
        "days": scan_days,
        "proposable_statuses": PROPOSABLE_STATUSES,
        "flash": flash,
    }
    return render_page(request, "tracker_mail.html", ctx)


@router.post("/tracker/mail/scan")
def tracker_mail_scan(
    request: Request,
    days: str = Form("10"),
    folders: list[str] = Form(default=[]),
    auto_apply: str = Form(""),
) -> Response:
    s: Settings = request.app.state.settings
    try:
        chosen_days = int(days.strip()) if days.strip() else s.mail_scan_days
    except ValueError:
        chosen_days = s.mail_scan_days
    chosen_days = min(max(chosen_days, 1), 365)
    owner = _mail_owner(request)
    try:
        result = scan(
            s,
            source=request.app.state.mail_source,
            folders=folders or None,
            days=chosen_days,
            auto_apply=bool(auto_apply.strip()),
        )
    except TailrdError as exc:
        return error_page(request, exc, "/tracker/mail")

    request.app.state.mail_owner = owner
    request.app.state.mail_pending = result.proposals
    request.app.state.mail_unmatched = result.unmatched
    request.app.state.mail_last_folders = list(result.folders)
    request.app.state.mail_last_days = chosen_days
    folder_names = ", ".join(FOLDER_LABELS[f] for f in result.folders)
    updated_items = [a for a in result.applied if a.done]
    misfiled = sum(1 for p in result.proposals if p.misfiled) + sum(
        1 for a in updated_items if a.proposal.misfiled
    )

    parts = [f"Checked {result.read} email{'' if result.read == 1 else 's'} in {folder_names}."]
    if updated_items:
        counts: dict[str, int] = {}
        for a in updated_items:
            st = a.proposal.proposed_status
            counts[st] = counts.get(st, 0) + 1
        breakdown = ", ".join(f"{n} {st}" for st, n in counts.items())
        parts.append(
            f"Updated {len(updated_items)} application{'' if len(updated_items) == 1 else 's'} "
            f"in Applications tracker ({breakdown})."
        )
    if result.proposals:
        parts.append(
            f"{len(result.proposals)} proposed update{'' if len(result.proposals) == 1 else 's'} "
            "ready to review."
        )
    elif not updated_items:
        parts.append("0 new updates found.")
    if result.unmatched:
        n = len(result.unmatched)
        parts.append(
            f"{n} employer repl{'y' if n == 1 else 'ies'} matched no tracked application (listed below)."
        )
    if misfiled:
        parts.append(
            f"Warning: {misfiled} interview or offer email{'s' if misfiled != 1 else ''} "
            "found in Spam or Trash."
        )
    set_flash(request, " ".join(parts))
    return redirect("/tracker/mail")


@router.post("/tracker/mail/defaults")
def tracker_mail_save_defaults(
    request: Request,
    days: str = Form("10"),
    folders: list[str] = Form(default=[]),
) -> Response:
    s: Settings = request.app.state.settings
    try:
        chosen_days = int(days.strip()) if days.strip() else s.mail_scan_days
    except ValueError:
        chosen_days = s.mail_scan_days
    chosen_days = min(max(chosen_days, 1), 365)
    try:
        picked = folders_from(s, folders)
        csv_folders = ",".join(picked)
        update_env_file(
            request.app.state.env_path,
            {
                "TAILRD_MAIL_FOLDERS": csv_folders,
                "TAILRD_MAIL_SCAN_DAYS": str(chosen_days),
            },
        )
    except TailrdError as exc:
        return error_page(request, exc, "/tracker/mail")
    s.mail_folders = csv_folders
    s.mail_scan_days = chosen_days
    request.app.state.mail_last_folders = list(picked)
    request.app.state.mail_last_days = chosen_days
    names = ", ".join(FOLDER_LABELS[f] for f in picked)
    set_flash(
        request,
        f"Saved default Gmail scan settings ({names}, last {chosen_days} days).",
    )
    return redirect("/tracker/mail")


@router.post("/tracker/mail/decide")
async def tracker_mail_decide(request: Request) -> Response:
    s: Settings = request.app.state.settings
    form = await request.form()
    keys = [str(v) for v in form.getlist("keys") if str(v)]
    decision = str(form.get("decision") or "apply")
    if not keys:
        set_flash(request, "Select at least one proposed update first.")
        return redirect("/tracker/mail")

    drop_other_profiles_mail(request)
    selected_keys = set(keys)
    pending: list[Proposal] = list(request.app.state.mail_pending)
    chosen = [p for p in pending if p.key in selected_keys]
    remaining = [p for p in pending if p.key not in selected_keys]
    request.app.state.mail_pending = remaining

    if decision == "dismiss":
        count = len(chosen)
        set_flash(request, f"Dismissed {count} proposed update{'' if count == 1 else 's'}.")
        return redirect("/tracker/mail")

    overrides: dict[str, Status] = {}
    for k in keys:
        status_val = str(form.get(f"status:{k}") or "").strip()
        if status_val in STATUSES:
            overrides[k] = status_val  # type: ignore[assignment]
    results = apply_proposals(s, chosen, overrides=overrides)
    done = [r for r in results if r.done]
    skipped = [r for r in results if not r.done]
    parts = [
        f"Updated {len(done)} application{'' if len(done) == 1 else 's'} in Applications tracker."
    ]
    if skipped:
        parts.append(f"Skipped {len(skipped)} ({', '.join(r.reason for r in skipped[:3])}).")
    set_flash(request, " ".join(parts))
    return redirect("/tracker/mail")
