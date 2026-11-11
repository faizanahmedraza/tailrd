"""Job pages: paste or link, review what the job asks, answer follow-up questions."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tailrd.errors import JdIncompleteError, TailrdError
from tailrd.gaps.detector import detect_gaps
from tailrd.gaps.service import AnswerChoice, record_answers
from tailrd.jd.dupes import find_duplicate
from tailrd.jd.extractor import ExtractResult, complete_jd, extract_jd
from tailrd.jd.intake import get_job_text
from tailrd.llm.base import LlmClient
from tailrd.llm.factory import try_create_client
from tailrd.llm.ollama import is_ollama_reachable
from tailrd.models.application import Application
from tailrd.models.gaps import Gap
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord
from tailrd.pipeline import RunResult
from tailrd.profile.answers import AnswersLog
from tailrd.profile.store import ProfileStore
from tailrd.tracker.repo import TrackerRepo

router = APIRouter()


@dataclass
class JobSession:
    result: ExtractResult
    jd: JobDescription | None
    gaps: list[Gap] | None = None
    duplicate: Application | None = None
    done: list[str] = field(default_factory=list)
    answers: list[AnswerRecord] = field(default_factory=list)
    run: RunResult | None = None


def job_sessions(request: Request) -> dict[str, JobSession]:
    sessions: dict[str, JobSession] = request.app.state.jobs
    return sessions


def render_job_page(
    request: Request, name: str, ctx: dict[str, Any], status: int = 200
) -> Response:
    response: Response = request.app.state.templates.TemplateResponse(
        request, name, ctx, status_code=status
    )
    return response


def job_error(request: Request, exc: TailrdError, back: str) -> Response:
    return render_job_page(request, "error.html", {"message": exc.user_message, "back": back}, 400)


def llm_for(request: Request) -> LlmClient | None:
    override: LlmClient | None = getattr(request.app.state, "llm", None)
    if override is not None:
        return override
    settings = request.app.state.settings
    if settings.llm_provider == "ollama" and not is_ollama_reachable(settings.llm_base_url):
        return None
    client, _reason = try_create_client(settings)
    return client


@router.get("/jobs/new", response_class=HTMLResponse)
async def new_job(request: Request) -> Response:
    store = ProfileStore(request.app.state.settings.profile_dir)
    return render_job_page(
        request,
        "jobs_new.html",
        {"has_profile": store.exists()},
    )


@router.post("/jobs/analyze")
async def analyze(
    request: Request, text: str = Form(""), url: str = Form(""), use_ai: str = Form("")
) -> Response:
    settings = request.app.state.settings
    try:
        job_text, source_url = get_job_text(text, url, proxy=settings.http_proxy)
        result = extract_jd(job_text, llm_for(request) if use_ai else None, source_url=source_url)
    except TailrdError as exc:
        return job_error(request, exc, "/jobs/new")
    session = JobSession(result, None if result.missing else result.jd)
    if session.jd is not None:
        session.duplicate = find_duplicate(TrackerRepo(settings.data_dir / "tailrd.db"), session.jd)
    sid = secrets.token_urlsafe(8)
    job_sessions(request)[sid] = session
    return RedirectResponse(f"/jobs/{sid}", status_code=303)


def _ensure_gaps(request: Request, session: JobSession) -> bool:
    """Compute questions once the job is complete and a profile exists. Returns has_profile."""
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if profile is None or session.jd is None:
        return profile is not None
    if session.gaps is None:
        log = AnswersLog(store.answers_path)
        session.gaps = detect_gaps(
            profile, session.jd, log.answered(only_saved=True), log.known_gaps(), date.today()
        )
    return True


@router.get("/jobs/{sid}", response_class=HTMLResponse)
async def job_page(request: Request, sid: str) -> Response:
    session = job_sessions(request).get(sid)
    if session is None:
        return RedirectResponse("/jobs/new", status_code=303)
    has_profile = _ensure_gaps(request, session)
    ctx = {
        "sid": sid,
        "session": session,
        "jd": session.jd or session.result.jd,
        "missing": [] if session.jd else session.result.missing,
        "has_profile": has_profile,
        "gaps": session.gaps or [],
        "source": session.result.source,
    }
    return render_job_page(request, "jobs_review.html", ctx)


@router.post("/jobs/{sid}/complete")
async def complete(
    request: Request, sid: str, company: str = Form(""), role_title: str = Form("")
) -> Response:
    session = job_sessions(request).get(sid)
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
    return RedirectResponse(f"/jobs/{sid}", status_code=303)


@router.post("/jobs/{sid}/answers")
async def answers(request: Request, sid: str) -> Response:
    session = job_sessions(request).get(sid)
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
    ctx = {
        "sid": sid, "jd": session.jd, "answered": answered, "skipped": len(records) - answered,
        "saved": sum(r.save_to_profile for r in records),
    }  # fmt: skip
    session.gaps = []
    return render_job_page(request, "jobs_done.html", ctx)
