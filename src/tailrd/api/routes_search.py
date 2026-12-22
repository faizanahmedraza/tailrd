"""Web routes for optional remote-AI job search."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from tailrd.ai_status import job_search_status
from tailrd.api.routes_profile import error_page, redirect, render_page, set_flash
from tailrd.errors import PlanLimitError, ProfileValidationError, TailrdError
from tailrd.llm.base import WebSearchClient
from tailrd.profile.registry import ProfileRegistry
from tailrd.search.cache import SearchCache
from tailrd.search.models import (
    COMPANY_SIZE_CHOICES,
    COMPANY_TYPE_CHOICES,
    COMPANY_TYPE_LABELS,
    EMPLOYMENT_CHOICES,
    REMOTE_CHOICES,
    SENIORITY_CHOICES,
    CompanySize,
    CompanyType,
    EmploymentType,
    RemotePreference,
    SearchPreferences,
    SearchRun,
    SeniorityLevel,
)
from tailrd.search.service import ensure_job_search_ready, run_job_search
from tailrd.search.store import SearchPreferencesStore
from tailrd.search.verify import exclude_applied_from_run
from tailrd.tracker.repo import TrackerRepo

router = APIRouter()

PER_PAGE = 20

_VALID_REMOTE: dict[str, RemotePreference] = {k: k for k, _ in REMOTE_CHOICES}
_VALID_EMP: dict[str, EmploymentType] = {k: k for k, _ in EMPLOYMENT_CHOICES}
_VALID_SEN: dict[str, SeniorityLevel] = {k: k for k, _ in SENIORITY_CHOICES}
_VALID_SIZE: dict[str, CompanySize] = {k: k for k, _ in COMPANY_SIZE_CHOICES}
_VALID_TYPE: dict[str, CompanyType] = {k: k for k, _ in COMPANY_TYPE_CHOICES}
_VALID_LANG: dict[str, Literal["en", "de"]] = {"en": "en", "de": "de"}


def _prefs_store(request: Request) -> SearchPreferencesStore:
    return SearchPreferencesStore(
        ProfileRegistry(request.app.state.settings.data_dir).search_prefs_path()
    )


def _search_cache(request: Request) -> SearchCache:
    return SearchCache(request.app.state.settings.data_dir / "tailrd.db")


def _split_terms(raw: object) -> list[str]:
    if not isinstance(raw, str):
        return []
    parts: list[str] = []
    for chunk in raw.replace("\n", ",").split(","):
        item = chunk.strip()
        if item:
            parts.append(item)
    return parts


async def _prefs_from_request(request: Request) -> SearchPreferences:
    form = await request.form()
    name = str(form.get("name") or "Default").strip() or "Default"
    roles = _split_terms(form.get("roles"))
    keywords = _split_terms(form.get("keywords"))
    if not (roles or keywords):
        raise ProfileValidationError("Add at least one desired role or keyword.")
    remote_raw = str(form.get("remote") or "any").strip()
    remote = _VALID_REMOTE.get(remote_raw, "any")
    emp_types = [
        _VALID_EMP[str(v)] for v in form.getlist("employment_types") if str(v) in _VALID_EMP
    ]
    seniority = [_VALID_SEN[str(v)] for v in form.getlist("seniority") if str(v) in _VALID_SEN]
    company_sizes = [
        _VALID_SIZE[str(v)] for v in form.getlist("company_sizes") if str(v) in _VALID_SIZE
    ]
    company_types = [
        _VALID_TYPE[str(v)] for v in form.getlist("company_types") if str(v) in _VALID_TYPE
    ]
    languages = [_VALID_LANG[str(v)] for v in form.getlist("languages") if str(v) in _VALID_LANG]
    days_raw = str(form.get("posted_within_days") or "").strip()
    posted_days: int | None
    if not days_raw:
        posted_days = None
    else:
        try:
            posted_days = max(1, min(365, int(days_raw)))
        except ValueError as exc:
            raise ProfileValidationError("Posted within days must be a whole number.") from exc
    max_raw = str(form.get("max_results") or "15").strip()
    try:
        max_results = max(1, min(50, int(max_raw)))
    except ValueError as exc:
        raise ProfileValidationError("Max results must be a whole number.") from exc

    return SearchPreferences(
        name=name[:60],
        roles=roles,
        keywords=keywords,
        exclude_keywords=_split_terms(form.get("exclude_keywords")),
        locations=_split_terms(form.get("locations")),
        remote_locations=_split_terms(form.get("remote_locations")),
        remote=remote,
        employment_types=emp_types,
        seniority=seniority,
        languages=languages,
        posted_within_days=posted_days,
        exclude_companies=_split_terms(form.get("exclude_companies")),
        include_sites=_split_terms(form.get("include_sites")),
        exclude_sites=_split_terms(form.get("exclude_sites")),
        include_job_boards=bool(form.get("include_job_boards")),
        include_company_sites=bool(form.get("include_company_sites")),
        company_sizes=company_sizes,
        company_types=company_types,
        include_unverified=bool(form.get("include_unverified")),
        max_results=max_results,
    )


def _search_ctx(
    request: Request,
    *,
    prefs: SearchPreferences | None = None,
    page: int = 1,
    plan_error: str = "",
    search_error: str = "",
) -> dict[str, object]:
    settings = request.app.state.settings
    status = job_search_status(settings)
    flash, request.app.state.flash = request.app.state.flash, None
    store_data = _prefs_store(request).load_all()
    active_prefs = prefs
    if active_prefs is None:
        active_prefs = _prefs_store(request).get() or SearchPreferences()
    last_run: SearchRun | None = _search_cache(request).load() if status.active else None
    if last_run is not None:
        tracked_apps = TrackerRepo(settings.data_dir / "tailrd.db").list_all()
        last_run = exclude_applied_from_run(last_run, tracked_apps)
    all_results = last_run.results if last_run else []
    total_results = len(all_results)
    pages = max(1, (total_results + PER_PAGE - 1) // PER_PAGE)
    safe_page = max(1, min(page, pages))
    start = (safe_page - 1) * PER_PAGE
    results_page = all_results[start : start + PER_PAGE]
    return {
        "status": status,
        "inactive_reason": "" if status.active else status.reason,
        "flash": flash,
        "saved_profiles": store_data.profiles,
        "active_name": store_data.active_name,
        "prefs": active_prefs,
        "last_run": last_run,
        "results_page": results_page,
        "total_results": total_results,
        "page": safe_page,
        "pages": pages,
        "first_result": start + 1 if total_results else 0,
        "last_result": start + len(results_page),
        "remote_choices": REMOTE_CHOICES,
        "employment_choices": EMPLOYMENT_CHOICES,
        "seniority_choices": SENIORITY_CHOICES,
        "company_size_choices": COMPANY_SIZE_CHOICES,
        "company_type_choices": COMPANY_TYPE_CHOICES,
        "company_type_labels": COMPANY_TYPE_LABELS,
        "plan_error": plan_error,
        "search_error": search_error,
    }


@router.get("/search", response_class=HTMLResponse)
async def search_page(request: Request, page: int = 1) -> Response:
    return render_page(request, "search.html", _search_ctx(request, page=page))


@router.post("/search/prefs/select")
async def search_select_prefs(request: Request, name: str = Form(...)) -> Response:
    try:
        ensure_job_search_ready(request.app.state.settings)
        _prefs_store(request).set_active(name)
    except TailrdError as exc:
        return error_page(request, exc, "/search")
    set_flash(request, f"Loaded search preferences '{name}'.")
    return redirect("/search")


@router.post("/search/prefs/delete")
async def search_delete_prefs(request: Request, name: str = Form(...)) -> Response:
    try:
        ensure_job_search_ready(request.app.state.settings)
        _prefs_store(request).delete(name)
    except TailrdError as exc:
        return error_page(request, exc, "/search")
    set_flash(request, f"Removed preference set '{name}'.")
    return redirect("/search")


@router.post("/search/clear")
async def search_clear(request: Request) -> Response:
    _search_cache(request).clear()
    return redirect("/search")


@router.post("/search/run")
async def search_run_or_save(request: Request) -> Response:
    settings = request.app.state.settings
    try:
        ensure_job_search_ready(settings)
        form = await request.form()
        action = str(form.get("action") or "search")
        prefs = await _prefs_from_request(request)
        _prefs_store(request).save(prefs)
    except TailrdError as exc:
        return render_page(
            request, "search.html", _search_ctx(request, search_error=exc.user_message), 400
        )

    if action == "save":
        set_flash(request, f"Saved search preferences '{prefs.name}'.")
        return redirect("/search")

    override = getattr(request.app.state, "llm", None)
    search_client = override if isinstance(override, WebSearchClient) else None
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    try:
        run = run_job_search(prefs, settings, client=search_client, tracker_repo=repo)
    except PlanLimitError as exc:
        return render_page(
            request,
            "search.html",
            _search_ctx(request, prefs=prefs, plan_error=exc.user_message),
            402,
        )
    except TailrdError as exc:
        return render_page(
            request,
            "search.html",
            _search_ctx(request, prefs=prefs, search_error=exc.user_message),
            400,
        )

    _search_cache(request).save(run)
    return redirect("/search#search-results")
