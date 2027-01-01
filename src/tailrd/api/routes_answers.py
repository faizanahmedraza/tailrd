"""Answers to open-ended application questions, for any job: tracked or not."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from tailrd.api.routes_jobs import llm_for
from tailrd.api.routes_profile import error_page, redirect, render_page, set_flash
from tailrd.apply import collect_answers
from tailrd.errors import ProfileValidationError, TailrdError
from tailrd.essays.service import (
    AnswerTarget,
    find_tracker_matches,
    list_sheets,
    regenerate_answers,
    search_tracker_applications,
    target_for_application,
    target_for_folder,
    target_for_job,
    write_batch_and_save,
    write_email_and_save,
)
from tailrd.generate.answer_writer import (
    MAX_BATCH_QUESTIONS,
    MAX_NOTES,
    MAX_QUESTION,
    OPEN_LIMIT,
    QuestionSpec,
    parse_limit,
)
from tailrd.generate.email_writer import EMAIL_LABELS, MAX_RECIPIENT
from tailrd.jd.extractor import posting_text
from tailrd.jd.intake import get_job_text
from tailrd.llm.payload import GuardedLlmClient
from tailrd.profile.answers import AnswersLog
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.tracker.repo import TrackerRepo

router = APIRouter()
MAX_JOB_TEXT = 60_000


def _repo(request: Request) -> TrackerRepo:
    return TrackerRepo(request.app.state.settings.data_dir / "tailrd.db")


def _at(values: list[str], index: int) -> str:
    return values[index] if index < len(values) else ""


def _parse_question_rows(
    questions: list[str], limits: list[str], notes: list[str]
) -> tuple[list[QuestionSpec], list[dict[str, str]]]:
    """Parse parallel form inputs into validated QuestionSpec items plus raw rows for re-rendering."""
    count = max(len(questions), len(limits), len(notes), 1)
    raw_rows: list[dict[str, str]] = []
    specs: list[QuestionSpec] = []
    for i in range(count):
        q = _at(questions, i)
        lim = _at(limits, i)
        nt = _at(notes, i)
        if not (q.strip() or lim.strip() or nt.strip()) and count > 1:
            continue
        raw_rows.append({"question": q, "limit": lim, "notes": nt})
        if not q.strip() or len(q.strip()) > MAX_QUESTION:
            raise ProfileValidationError(
                f"Question {len(raw_rows)}: enter the question (up to {MAX_QUESTION} characters)."
            )
        parsed_limit = parse_limit(lim)
        if len(nt.strip()) > MAX_NOTES:
            raise ProfileValidationError(
                f"Question {len(raw_rows)}: your notes can have at most {MAX_NOTES} characters."
            )
        specs.append(QuestionSpec(q.strip(), parsed_limit, nt.strip()))
    if not specs:
        raise ProfileValidationError(
            f"Enter at least one question (up to {MAX_QUESTION} characters)."
        )
    if len(specs) > MAX_BATCH_QUESTIONS:
        raise ProfileValidationError(
            f"You can answer at most {MAX_BATCH_QUESTIONS} questions in one batch."
        )
    return specs, raw_rows


def _target(request: Request, app: str, f: str) -> AnswerTarget | None:
    """The job named by ?app=<tracker id> or ?f=<folder>, or None for a new one."""
    settings = request.app.state.settings
    if app.strip():
        try:
            found = _repo(request).get(int(app))
        except ValueError:
            found = None
        if found is None:
            raise ProfileValidationError("That application is not in your tracker.")
        return target_for_application(settings, found)
    if f.strip():
        return target_for_folder(settings, f)
    return None


def _page(
    request: Request,
    target: AnswerTarget | None,
    *,
    form: dict[str, Any] | None = None,
    matches: list[Any] | None = None,
    jump_query: str = "",
    jump_results: list[Any] | None = None,
    email: str = "",
    error: str | None = None,
    status: int = 200,
) -> Response:
    settings = request.app.state.settings
    flash, request.app.state.flash = request.app.state.flash, None
    profile = ProfileStore(settings.profile_dir).load()
    tracked_apps = _repo(request).list_all()
    form_data = dict(form or {})
    if not form_data.get("items"):
        form_data["items"] = [{"question": "", "limit": "", "notes": ""}]
    ctx: dict[str, Any] = {
        "target": target,
        "has_jd": bool(target and target.jd.raw_text.strip()),
        "answers": target.store.load().answers if target is not None else [],
        "sheets": list_sheets(settings),
        "tracked_apps": tracked_apps,
        "tracked_count": len(tracked_apps),
        "profile_name": ProfileRegistry(settings.data_dir).active().name,
        "has_profile": profile is not None,
        "ai_ready": llm_for(request) is not None,
        "form": form_data,
        "matches": matches or [],
        "jump_query": jump_query,
        "jump_results": jump_results,
        "error": error,
        "flash": flash,
        "max_question": MAX_QUESTION,
        "max_notes": MAX_NOTES,
        "max_batch": MAX_BATCH_QUESTIONS,
        "email_labels": EMAIL_LABELS,
        "email": email if email in EMAIL_LABELS else "",
        "max_recipient": MAX_RECIPIENT,
        "open_limit": OPEN_LIMIT,
    }
    return render_page(request, "answers.html", ctx, status)


@router.get("/answers", response_class=HTMLResponse)
async def answers_page(request: Request, app: str = "", f: str = "", email: str = "") -> Response:
    try:
        target = _target(request, app, f)
    except TailrdError as exc:
        return error_page(request, exc, "/answers")
    return _page(request, target, email=email)


@router.get("/answers/open", response_class=HTMLResponse)
async def open_from_tracker(request: Request, q: str = "") -> Response:
    """Jump straight to a tracked application by #number, number, company, role, or status."""
    cleaned = q.strip()[:160]
    apps = _repo(request).list_all()
    if not cleaned:
        return redirect("/answers")
    hits = search_tracker_applications(apps, cleaned, limit=12)
    if len(hits) == 1 and hits[0].id is not None:
        return redirect(f"/answers?app={hits[0].id}")
    if not hits:
        return _page(
            request,
            None,
            jump_query=cleaned,
            jump_results=[],
            error=f"No tracked application matched '{cleaned}'.",
            status=404,
        )
    return _page(request, None, jump_query=cleaned, jump_results=hits)


@router.get("/answers/lookup.json")
async def lookup(request: Request, company: str = "", role: str = "", q: str = "") -> Response:
    """Tracked applications matching either a live search query (including #number) or a typed
    company/role pair."""
    apps = _repo(request).list_all()
    if q.strip() or (not company.strip() and not role.strip()):
        found = search_tracker_applications(apps, q[:160], limit=12)
        return JSONResponse(
            {
                "matches": [
                    {
                        "id": a.id,
                        "company": a.company,
                        "role": a.role,
                        "status": a.status,
                        "kind": "search",
                        "label": a.job_id or a.status,
                    }
                    for a in found
                ]
            },
            headers={"Cache-Control": "no-store"},
        )
    matches = find_tracker_matches(apps, company[:120], role[:160])
    return JSONResponse(
        {
            "matches": [
                {
                    "id": m.application.id,
                    "company": m.application.company,
                    "role": m.application.role,
                    "status": m.application.status,
                    "kind": m.kind,
                    "label": m.label,
                }
                for m in matches
            ]
        },
        headers={"Cache-Control": "no-store"},
    )


@router.post("/answers/write")
def write(
    request: Request,
    app: str = Form(""),
    f: str = Form(""),
    company: str = Form(""),
    role: str = Form(""),
    job_text: str = Form(""),
    job_url: str = Form(""),
    question: list[str] = Form([]),
    limit: list[str] = Form([]),
    notes: list[str] = Form([]),
    link: str = Form(""),
) -> Response:
    """Write one or more answers in a single AI call. For a job typed in by hand that the tracker
    may already know, the user first picks the tracked application or confirms it is a new one."""
    settings = request.app.state.settings
    raw_items = [
        {
            "question": _at(question, i),
            "limit": _at(limit, i),
            "notes": _at(notes, i),
        }
        for i in range(max(len(question), len(limit), len(notes), 1))
    ]
    form: dict[str, Any] = {
        "company": company,
        "role": role,
        "job_text": job_text,
        "job_url": job_url,
        "items": raw_items,
    }
    store = ProfileStore(settings.profile_dir)
    target: AnswerTarget | None = None
    try:
        specs, kept_rows = _parse_question_rows(question, limit, notes)
        form["items"] = kept_rows
        if len(job_text) > MAX_JOB_TEXT:
            raise ProfileValidationError("The job text is too long. Paste only the posting.")
        target = _target(request, app, f)
        if target is None and link.startswith("app:"):
            target = _target(request, link[4:], "")
        if target is None:
            matches = find_tracker_matches(_repo(request).list_all(), company, role)
            if matches and link != "new":
                return _page(request, None, form=form, matches=matches)
            text, source = (
                get_job_text(job_text, job_url, proxy=settings.http_proxy)
                if job_text.strip() or job_url.strip()
                else ("", None)
            )
            target = target_for_job(settings, company, role, text, source)
        elif not target.jd.raw_text.strip() and (job_text.strip() or job_url.strip()):
            text, source = get_job_text(job_text, job_url, proxy=settings.http_proxy)
            text = target.job_text = posting_text(text)
            target.jd = target.jd.model_copy(
                update={"raw_text": text, "source_url": source or target.jd.source_url}
            )
        profile = store.load()
        if profile is None:
            raise ProfileValidationError("Create your profile first, then write answers from it.")
        llm = llm_for(request)
        inputs = collect_answers(AnswersLog(store.answers_path))
        saved_list = write_batch_and_save(
            target,
            profile,
            GuardedLlmClient(llm, profile) if llm is not None else None,
            specs,
            answers=inputs.answers,
            profile_name=ProfileRegistry(settings.data_dir).active().name,
        )
    except TailrdError as exc:
        return _page(request, target, form=form, error=exc.user_message, status=400)
    n = len(saved_list)
    noun = "Answer" if n == 1 else f"{n} answers"
    set_flash(
        request,
        f"{noun} written and saved in this job's folder. Review before you copy.",
    )
    return redirect(f"/answers?{target.query}#{saved_list[-1].id}")


@router.post("/answers/email")
def write_email_draft(
    request: Request,
    app: str = Form(...),
    kind: str = Form(...),
    recipient: str = Form(""),
    notes: str = Form(""),
) -> Response:
    """Draft a follow-up, thank-you or cold email. Tailrd never sends it."""
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    target: AnswerTarget | None = None
    try:
        target = _target(request, app, "")
        chosen = next((k for k in EMAIL_LABELS if k == kind), None)
        profile = store.load()
        if target is None or chosen is None or profile is None:
            raise ProfileValidationError(
                "Create your profile first, then choose an application and the kind of email."
            )
        llm = llm_for(request)
        saved = write_email_and_save(
            target, profile, GuardedLlmClient(llm, profile) if llm is not None else None, chosen,
            recipient=recipient, notes=notes,
            answers=collect_answers(AnswersLog(store.answers_path)).answers,
            profile_name=ProfileRegistry(settings.data_dir).active().name,
        )  # fmt: skip
    except TailrdError as exc:
        return _page(request, target, email=kind, error=exc.user_message, status=400)
    set_flash(request, "Email drafted. Read it, change what you like, then send it yourself.")
    return redirect(f"/answers?{target.query}#{saved.id}")


@router.get("/answers/export.md")
async def export_markdown(request: Request, app: str = "", f: str = "") -> Response:
    try:
        target = _target(request, app, f)
        if target is None or not target.store.md_path.is_file():
            return Response(status_code=404)
        content = target.store.md_path.read_text(encoding="utf-8")
    except (TailrdError, OSError):
        return Response(status_code=404)
    return Response(
        content,
        media_type="text/markdown; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/answers/edit")
def edit(
    request: Request,
    answer_id: str = Form(...),
    text: str = Form(""),
    app: str = Form(""),
    f: str = Form(""),
) -> Response:
    try:
        target = _target(request, app, f)
        if target is None:
            raise ProfileValidationError("Choose the job first.")
        target.store.update_text(answer_id, text)
    except TailrdError as exc:
        return error_page(request, exc, "/answers")
    set_flash(request, "Your edit is saved.")
    return redirect(f"/answers?{target.query}#{answer_id}")


@router.post("/answers/regenerate")
def regenerate(
    request: Request,
    answer_id: str = Form(""),
    limit: str = Form(""),
    limit_set: str = Form(""),
    app: str = Form(""),
    f: str = Form(""),
) -> Response:
    """Regenerate one saved answer (when answer_id is given) or all saved answers in place."""
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    target: AnswerTarget | None = None
    cleaned_id = answer_id.strip() or None
    try:
        target = _target(request, app, f)
        if target is None:
            raise ProfileValidationError("Choose the job first.")
        profile = store.load()
        if profile is None:
            raise ProfileValidationError(
                "Create your profile first, then regenerate answers from it."
            )
        update_limit = cleaned_id is not None and (bool(limit_set) or bool(limit.strip()))
        parsed_limit = parse_limit(limit) if update_limit else None
        llm = llm_for(request)
        inputs = collect_answers(AnswersLog(store.answers_path))
        regenerated = regenerate_answers(
            target,
            profile,
            GuardedLlmClient(llm, profile) if llm is not None else None,
            answer_id=cleaned_id,
            limit=parsed_limit,
            update_limit=update_limit,
            answers=inputs.answers,
            profile_name=ProfileRegistry(settings.data_dir).active().name,
        )
    except TailrdError as exc:
        back = f"/answers?{target.query}" if target is not None else "/answers"
        return error_page(request, exc, back)
    if cleaned_id is not None or len(regenerated) == 1:
        msg = "Answer regenerated and saved. Review before you copy."
    else:
        msg = f"Regenerated {len(regenerated)} answers and saved. Review before you copy."
    set_flash(request, msg)
    anchor = cleaned_id or "saved-answers"
    return redirect(f"/answers?{target.query}#{anchor}")


@router.post("/answers/sent")
def mark_sent(
    request: Request, answer_id: str = Form(...), app: str = Form(""), f: str = Form("")
) -> Response:
    """Keep this answer's saved text as the one that was submitted."""
    try:
        target = _target(request, app, f)
        if target is None:
            raise ProfileValidationError("Choose the job first.")
        answer = target.store.get(answer_id)
        target.store.record_sent(
            [(answer.question, answer.text)], company=target.company, role=target.role
        )
    except TailrdError as exc:
        return error_page(request, exc, "/answers")
    set_flash(request, "Saved as sent.")
    return redirect(f"/answers?{target.query}")


@router.post("/answers/delete")
def delete(
    request: Request, answer_id: str = Form(...), app: str = Form(""), f: str = Form("")
) -> Response:
    try:
        target = _target(request, app, f)
        if target is None:
            raise ProfileValidationError("Choose the job first.")
        removed = target.store.delete(answer_id)
    except TailrdError as exc:
        return error_page(request, exc, "/answers")
    set_flash(request, "Answer deleted." if removed else "That answer was already deleted.")
    return redirect(f"/answers?{target.query}")
