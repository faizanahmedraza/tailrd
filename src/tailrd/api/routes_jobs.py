"""Job pages: paste or link, review what the job asks, answer follow-up questions."""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from functools import lru_cache, partial
from typing import Any, Literal

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from tailrd.ai_status import ai_status
from tailrd.errors import (
    JdIncompleteError,
    TailrdError,
    error_context,
    format_error_detail_terminal,
)
from tailrd.gaps.detector import detect_gaps
from tailrd.gaps.service import AnswerChoice, record_answers
from tailrd.gaps.suggest import suggest_answers
from tailrd.generate.answer_writer import AnswerResult
from tailrd.jd.check import JobCheck, check_job
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.jd.dupes import find_duplicate
from tailrd.jd.extractor import ExtractResult, complete_jd, extract_jd
from tailrd.jd.fetcher import DownloadedPage, download_page
from tailrd.jd.intake import get_job_text
from tailrd.llm.base import LlmClient
from tailrd.llm.factory import try_create_client
from tailrd.models.application import Application
from tailrd.models.documents import ApplicationOptions
from tailrd.models.gaps import Gap
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord, Skill
from tailrd.pipeline import RunResult
from tailrd.profile.answers import AnswersLog
from tailrd.profile.store import ProfileStore
from tailrd.rag.similar import Hints, hints_for
from tailrd.tracker.repo import TrackerRepo
from tailrd.tracker.shared import blocked_reason, job_of

router = APIRouter()
log = logging.getLogger(__name__)


@dataclass
class JobSession:
    result: ExtractResult
    jd: JobDescription | None
    gaps: list[Gap] | None = None
    duplicate: Application | None = None
    check: JobCheck | None = None  # go or no-go, shown on the review page
    done: list[str] = field(default_factory=list)
    answers: list[AnswerRecord] = field(default_factory=list)
    run: RunResult | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    step: Literal["review", "options"] = "review"
    generated: bool = False
    suggestions: dict[str, list[str]] = field(default_factory=dict)  # question key to AI options
    suggested: bool = False  # suggestions were asked for
    options: ApplicationOptions | None = None  # of the last run, to redo it in place
    use_ai: bool = False
    extra_skills: list[Skill] = field(default_factory=list)  # for this application only
    questions: list[AnswerResult] = field(default_factory=list)  # written answers, this session
    progress: list[str] = field(default_factory=list)  # steps of the run in progress, for the page


def job_sessions(request: Request) -> dict[str, JobSession]:
    sessions: dict[str, JobSession] = request.app.state.jobs
    return sessions


def reached_step(session: JobSession) -> int:
    """Furthest of the four steps this job got to (1 job, 2 review, 3 options, 4 report)."""
    if session.run is not None:
        return 4
    return 3 if session.step == "options" and session.jd is not None else 2


def draft_store(request: Request) -> DraftStore:
    return DraftStore(request.app.state.settings.data_dir / "drafts")


def save_draft(request: Request, sid: str, session: JobSession) -> None:
    """Keep the job on disk so it can be resumed later. A failed write must not stop the flow."""
    record = DraftRecord(
        id=sid,
        created_at=session.created_at,
        source=session.result.source,
        result_jd=session.result.jd,
        jd=session.jd,
        missing=session.result.missing,
        warnings=session.result.warnings,
        injection_flags=session.result.injection_flags,
        answers=session.answers,
        step=session.step,
        generated=session.generated,
    )
    try:
        draft_store(request).save(record)
    except OSError:
        log.warning("Could not save the job draft %s", sid, exc_info=True)


def get_session(request: Request, sid: str) -> JobSession | None:
    """The job in memory, or the saved draft after a restart."""
    sessions = job_sessions(request)
    session = sessions.get(sid)
    if session is not None:
        return session
    record = draft_store(request).load(sid)
    if record is None:
        return None
    session = JobSession(
        ExtractResult(
            record.result_jd, record.source, record.missing, record.warnings, record.injection_flags
        ),
        record.jd,
        answers=record.answers,
        created_at=record.created_at,
        step=record.step,
        generated=record.generated,
    )
    if session.jd is not None and not record.generated:
        settings = request.app.state.settings
        session.duplicate = find_duplicate(TrackerRepo(settings.data_dir / "tailrd.db"), session.jd)
    sessions[sid] = session
    return session


def render_job_page(
    request: Request, name: str, ctx: dict[str, Any], status: int = 200
) -> Response:
    response: Response = request.app.state.templates.TemplateResponse(
        request, name, ctx, status_code=status
    )
    return response


def job_error(request: Request, exc: TailrdError, back: str) -> Response:
    is_dev = request.app.state.settings.is_dev
    if is_dev:
        log.warning("Job error: %s\n%s", exc.user_message, format_error_detail_terminal(exc))
    return render_job_page(request, "error.html", error_context(is_dev, exc, back), 400)


def llm_for(request: Request) -> LlmClient | None:
    override: LlmClient | None = getattr(request.app.state, "llm", None)
    if override is not None:
        return override
    settings = request.app.state.settings
    if settings.llm_provider == "ollama" and not ai_status(settings).ready:
        return None  # not running, or the model is not installed: asking it would only fail
    client, _reason = try_create_client(settings)
    return client


@router.get("/jobs/new", response_class=HTMLResponse)
async def new_job(request: Request) -> Response:
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    apps = TrackerRepo(settings.data_dir / "tailrd.db").list_all()
    return render_job_page(
        request,
        "jobs_new.html",
        {
            "has_profile": store.exists(),
            "drafts": draft_store(request).list_open(apps),
            "draft_apps": [a for a in apps if a.status == "draft"],
        },
    )


def _check(
    request: Request, jd: JobDescription, downloader: Callable[[str], DownloadedPage] | None = None
) -> JobCheck:
    settings = request.app.state.settings
    return check_job(
        jd, ProfileStore(settings.profile_dir).load(), TrackerRepo(settings.data_dir / "tailrd.db"),
        date.today(), proxy=settings.http_proxy, downloader=downloader,
        blocked=blocked_reason(settings, job_of(jd)),
    )  # fmt: skip


@router.post("/jobs/analyze")
def analyze(
    request: Request,
    text: str = Form(""),
    url: str = Form(""),
    use_ai: str = Form(""),
    checked: str = Form(""),
) -> Response:
    settings = request.app.state.settings
    fetch = lru_cache(partial(download_page, proxy=settings.http_proxy))  # checked twice, read once
    try:
        job_text, source_url = get_job_text(text, url, proxy=settings.http_proxy)
        llm = llm_for(request) if use_ai else None
        if llm is not None and not checked:
            rough = extract_jd(job_text, None, source_url=source_url).jd  # simple rules, no AI call
            found = _check(request, rough, fetch)
            if not found.go:
                ctx = {"check": found, "jd": rough, "text": job_text, "url": source_url or ""}
                return render_job_page(request, "jobs_check.html", ctx)
        result = extract_jd(job_text, llm, source_url=source_url)
    except TailrdError as exc:
        return job_error(request, exc, "/jobs/new")
    same = draft_store(request).find_same(result.jd)
    if same is not None:  # the same job again: carry on with the draft instead of a second one
        resumed = get_session(request, same.id)
        if resumed is not None:
            if resumed.jd is not None:
                resumed.duplicate = find_duplicate(
                    TrackerRepo(settings.data_dir / "tailrd.db"), resumed.jd
                )
                resumed.check = _check(request, resumed.jd, fetch)
            if resumed.generated:
                resumed.generated = False
                save_draft(request, same.id, resumed)
            return RedirectResponse(f"/jobs/{same.id}?resumed=1", status_code=303)
    session = JobSession(result, None if result.missing else result.jd)
    if session.jd is not None:
        session.duplicate = find_duplicate(TrackerRepo(settings.data_dir / "tailrd.db"), session.jd)
        session.check = _check(request, session.jd, fetch)
    sid = secrets.token_urlsafe(8)
    job_sessions(request)[sid] = session
    save_draft(request, sid, session)
    return RedirectResponse(f"/jobs/{sid}", status_code=303)


def _ensure_gaps(request: Request, session: JobSession) -> bool:
    """Work out the open questions for a complete job. Returns whether a profile exists."""
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None or session.jd is None:
        return profile is not None
    # Recomputed on every visit, so a profile edited in between (or a restart) is respected.
    log = AnswersLog(store.answers_path)
    handled = {r.question_key for r in session.answers}
    session.gaps = [
        g
        for g in detect_gaps(
            profile, session.jd, log.answered(only_saved=True), log.known_gaps(), date.today()
        )
        if g.question.key not in handled
    ]
    return True


@router.get("/jobs/{sid}", response_class=HTMLResponse)
async def job_page(request: Request, sid: str, resumed: str = "") -> Response:
    session = get_session(request, sid)
    if session is None:
        return RedirectResponse("/jobs/new", status_code=303)
    has_profile = _ensure_gaps(request, session)
    hints = Hints({}, [])
    jd_now = session.jd
    profile = ProfileStore(request.app.state.settings.profile_dir).load() if has_profile else None
    if profile is not None and jd_now is not None:
        hints = hints_for(
            request.app.state.settings, profile, jd_now,
            [(g.question.key, g.question.text) for g in session.gaps or []],
            session.duplicate.id if session.duplicate else None,
        )  # fmt: skip
    ctx = {
        "similar": hints.answers,
        "similar_apps": hints.applications,
        "sid": sid,
        "session": session,
        "jd": session.jd or session.result.jd,
        "missing": [] if session.jd else session.result.missing,
        "has_profile": has_profile,
        "gaps": session.gaps or [],
        "source": session.result.source,
        "suggestions": session.suggestions,
        "suggested": session.suggested,
        "reached": reached_step(session),
        "resumed": bool(resumed),
        "ai_ready": bool(session.gaps) and llm_for(request) is not None,
    }
    return render_job_page(request, "jobs_review.html", ctx)


@router.post("/jobs/{sid}/suggest")
def suggest(request: Request, sid: str) -> Response:
    """JSON for the in-page button: suggestions by question key, or an error message."""
    session = get_session(request, sid)
    if session is None or session.jd is None:
        return JSONResponse(
            {"error": "This job was not found. Open it again from the home page."}, 404
        )
    profile = ProfileStore(request.app.state.settings.profile_dir).load()
    llm = llm_for(request)
    if profile is None or llm is None:
        return JSONResponse(
            {"error": "AI suggestions need a saved profile and a working AI model."}, 400
        )
    _ensure_gaps(request, session)
    try:
        session.suggestions = suggest_answers(profile, session.gaps or [], llm)
    except TailrdError as exc:
        return JSONResponse({"error": exc.user_message}, 400)
    session.suggested = True
    return JSONResponse({"suggestions": session.suggestions, "asked": len(session.gaps or [])})


@router.post("/jobs/{sid}/complete")
def complete(
    request: Request, sid: str, company: str = Form(""), role_title: str = Form("")
) -> Response:
    session = get_session(request, sid)
    if session is None:
        return RedirectResponse("/jobs/new", status_code=303)
    try:
        session.jd = complete_jd(session.result, company=company, role_title=role_title)
    except JdIncompleteError as exc:
        ctx = {
            "sid": sid, "session": session, "jd": session.result.jd, "missing": session.result.missing,
            "has_profile": True, "gaps": [], "source": session.result.source, "error": exc.user_message,
        }  # fmt: skip
        return render_job_page(request, "jobs_review.html", ctx, 422)
    settings = request.app.state.settings
    session.duplicate = find_duplicate(TrackerRepo(settings.data_dir / "tailrd.db"), session.jd)
    session.check = _check(request, session.jd)
    save_draft(request, sid, session)
    return RedirectResponse(f"/jobs/{sid}", status_code=303)


@router.post("/jobs/{sid}/answers")
async def answers(request: Request, sid: str) -> Response:
    session = get_session(request, sid)
    if session is None or session.jd is None or session.gaps is None:
        return RedirectResponse("/jobs/new", status_code=303)
    form = await request.form()
    choices = [
        AnswerChoice(
            key=gap.question.key,
            answer=str(form.get(f"answer_{i}", "")),
            skip=bool(form.get(f"skip_{i}")),
            save=bool(form.get(f"save_{i}")),
        )
        for i, gap in enumerate(session.gaps)
    ]
    store = ProfileStore(request.app.state.settings.profile_dir)
    try:
        records = record_answers(
            AnswersLog(store.answers_path), store, session.gaps, choices, job_ref=session.jd.job_id
        )
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}")
    answered = sum(r.status == "answered" for r in records)
    session.answers = [*session.answers, *records]
    session.step = "options"
    save_draft(request, sid, session)
    ctx = {
        "sid": sid, "jd": session.jd, "answered": answered, "skipped": len(records) - answered,
        "saved": sum(r.save_to_profile for r in records),
        "reached": reached_step(session),
    }  # fmt: skip
    session.gaps = []
    return render_job_page(request, "jobs_done.html", ctx)


@router.post("/jobs/{sid}/discard")
async def discard(request: Request, sid: str, back: str = Form("")) -> Response:
    job_sessions(request).pop(sid, None)
    draft_store(request).delete(sid)
    target = back if back in ("/", "/tracker", "/jobs/new") or back.startswith("/tracker?") else "/"
    return RedirectResponse(target, status_code=303)
