"""Generate the documents for a job and show the report."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from tailrd.api.routes_jobs import (
    JobSession,
    get_session,
    job_error,
    job_sessions,
    llm_for,
    reached_step,
    render_job_page,
    save_draft,
)
from tailrd.apply import build_preview, collect_answers, make_options
from tailrd.config import Settings
from tailrd.errors import ProfileValidationError, TailrdError
from tailrd.essays.service import AnswerTarget, regenerate_answers
from tailrd.essays.store import AnswerSheetStore, SavedAnswer
from tailrd.generate.answer_writer import QuestionSpec, parse_limit, write_answers_batch
from tailrd.llm.payload import GuardedLlmClient
from tailrd.models.analysis import Analysis
from tailrd.models.profile import Profile, Skill
from tailrd.pipeline import (
    apply_review_note,
    assets_for,
    rewrite_letters,
    run_application,
)
from tailrd.profile import choices as ch
from tailrd.profile.answers import AnswersLog
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.service import ProfileService
from tailrd.profile.store import ProfileStore
from tailrd.rag.evidence import make_selector
from tailrd.rag.similar import hints_for
from tailrd.render.engine import TemplateRegistry
from tailrd.render.fonts import DOC_FONT_CHOICES, FONT_SIZE_CHOICES, LINE_SPACING_CHOICES
from tailrd.scoring.interview import DISCLAIMER

router = APIRouter()
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
PERSONAL_LABELS: dict[str, str] = {
    "birth_date": "Date of birth",
    "birth_place": "Place of birth",
    "nationality": "Nationality",
    "marital_status": "Marital status",
}


def _registry(request: Request) -> TemplateRegistry:
    registry: TemplateRegistry = request.app.state.registry
    return registry


def _default_letter(settings: Settings) -> str | None:
    chosen = settings.default_letter_layout
    return chosen if chosen and chosen != "auto" else None


def _parse_date(text: str, fallback: date) -> date:
    try:
        return date.fromisoformat(text.strip()) if text.strip() else fallback
    except ValueError as exc:
        raise ProfileValidationError("The date must look like 2026-11-07.") from exc


def _options_context(
    request: Request, sid: str, error: str | None = None
) -> dict[str, object] | None:
    session = get_session(request, sid)
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if session is None or session.jd is None or profile is None:
        return None
    registry = _registry(request)
    assets = assets_for(profile, store)
    default_lay = (
        settings.default_layout
        if settings.default_layout and settings.default_layout != "auto"
        else None
    )
    options = make_options(
        profile,
        session.jd,
        registry,
        assets,
        date.today(),
        layout=default_lay,
        letter_layout=_default_letter(settings),
        font_family=settings.doc_font,
        line_spacing=settings.doc_line_spacing,
        font_size=settings.doc_font_size or None,
        cv_mode=settings.cv_mode,
        review=settings.review_panel,
    )
    inputs = collect_answers(AnswersLog(store.answers_path), session.answers)
    shown, _ = build_preview(
        profile, session.jd, options, inputs.answers, make_selector(settings, profile, store)
    )
    layouts = registry.list("cv")
    return {
        "sid": sid,
        "reached": max(3, reached_step(session)),
        "jd": session.jd,
        "options": options,
        "layouts": layouts,
        "letter_layouts": registry.list("letter"),
        "doc_fonts": DOC_FONT_CHOICES,
        "line_spacings": LINE_SPACING_CHOICES,
        "font_sizes": FONT_SIZE_CHOICES,
        "default_layout": settings.default_layout or "auto",
        "has_photo": assets.photo is not None,
        "has_signature": assets.signature is not None,
        "personal": [
            (f, PERSONAL_LABELS[f]) for f in PERSONAL_LABELS if getattr(profile.personal, f)
        ],
        "preview": shown,
        "provider": settings.llm_provider,
        "is_local": settings.is_local_provider,
        "ai_ready": llm_for(request) is not None,
        "error": error,
    }


@router.get("/jobs/{sid}/options", response_class=HTMLResponse)
async def options_page(request: Request, sid: str) -> Response:
    ctx = _options_context(request, sid)
    if ctx is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    session = get_session(request, sid)
    if session is not None and session.step != "options":
        session.step = "options"
        save_draft(request, sid, session)
    return render_job_page(request, "jobs_options.html", ctx)


@router.post("/jobs/{sid}/generate")
def generate(
    request: Request,
    sid: str,
    language: str = Form("auto"),
    layout: str = Form(""),
    letter_layout: str = Form(""),
    font_family: str = Form(""),
    line_spacing: str = Form(""),
    font_size: str = Form(""),
    cv_mode: str = Form(""),
    photo: str = Form(""),
    signature: str = Form(""),
    letter_signature: str = Form(""),
    signatures_shown: str = Form(""),
    place: str = Form(""),
    on_date: str = Form("", alias="date"),
    interests: str = Form(""),
    certifications: str = Form(""),
    certifications_shown: str = Form(""),
    docx: str = Form(""),
    one_page: str = Form(""),
    attachments: str = Form(""),
    start_date: str = Form(""),
    use_ai: str = Form(""),
    review: str = Form(""),
    personal: list[str] = Form([]),
    documents: str = Form("both"),
) -> Response:
    session = get_session(request, sid)
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if session is None or session.jd is None or profile is None:
        return RedirectResponse("/jobs/new", status_code=303)
    registry = _registry(request)
    try:
        if language not in ("auto", "de", "en", "both"):
            raise ProfileValidationError("Choose German, English or both.")
        today = date.today()
        assets = assets_for(profile, store)
        chosen_layout = layout or (
            settings.default_layout
            if settings.default_layout and settings.default_layout != "auto"
            else None
        )
        chosen_font = font_family.strip() or settings.doc_font
        try:
            chosen_spacing = (
                float(line_spacing.strip()) if line_spacing.strip() else settings.doc_line_spacing
            )
        except ValueError:
            chosen_spacing = settings.doc_line_spacing
        try:
            chosen_size = float(font_size.strip()) if font_size.strip() else settings.doc_font_size
        except ValueError:
            chosen_size = settings.doc_font_size
        if chosen_size and not 8 <= chosen_size <= 14:
            chosen_size = 0.0
        options = make_options(
            profile, session.jd, registry, assets, today,
            language=language,  # type: ignore[arg-type]
            layout=chosen_layout,
            letter_layout=letter_layout or _default_letter(settings),
            photo=bool(photo), signature=bool(signature), place=place,
            letter_signature=bool(letter_signature) if signatures_shown else None,
            on_date=_parse_date(on_date, today),
            personal={p for p in personal if p in PERSONAL_LABELS},  # type: ignore[misc]
            interests=bool(interests), docx=bool(docx), cv_one_page=bool(one_page),
            certifications=bool(certifications) if certifications_shown else True,
            attachments=attachments.split(","), start_date=start_date,
            font_family=chosen_font, line_spacing=chosen_spacing, font_size=chosen_size or None,
            cv_mode=cv_mode if cv_mode in ("tailored", "strict") else settings.cv_mode,  # type: ignore[arg-type]
            letter=documents != "cv", review=bool(review) and bool(use_ai),
        )  # fmt: skip
        inputs = collect_answers(AnswersLog(store.answers_path), session.answers)
        session.progress = []
        result = run_application(
            settings, _with_session_skills(profile, session), session.jd, options,
            llm_for(request) if use_ai else None,
            answers=inputs.answers, answer_keys=inputs.answer_keys, known_gaps=inputs.known_gaps,
            registry=registry, on_progress=session.progress.append,
        )  # fmt: skip
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}/options")
    session.run = result
    session.options = options
    session.use_ai = bool(use_ai)
    session.generated = True
    save_draft(request, sid, session)
    return RedirectResponse(f"/jobs/{sid}/report", status_code=303)


def _with_session_skills(profile: Profile, session: JobSession) -> Profile:
    """The profile plus the skills given for this application only (never saved)."""
    have = {s.name.casefold() for s in profile.skills}
    extra = [s for s in session.extra_skills if s.name.casefold() not in have]
    return profile.model_copy(update={"skills": [*profile.skills, *extra]}) if extra else profile


def _skill_from_form(name: str, years: str, level: str, category: str) -> Skill:
    name = name.strip()
    if not name or len(name) > 60:
        raise ProfileValidationError("Enter the skill name.")
    if level and level not in ch.SKILL_LEVEL:
        raise ProfileValidationError("Choose one of the listed levels.")
    try:
        used = float(years.replace(",", ".")) if years.strip() else None
    except ValueError as exc:
        raise ProfileValidationError("Years of use must be a number.") from exc
    if used is not None and not 0 <= used <= 60:
        raise ProfileValidationError("Years of use must be between 0 and 60.")
    return Skill(name=name, category=category.strip()[:60] or None, level=level or None, years=used)


def _at(values: list[str], i: int) -> str:
    return values[i] if i < len(values) else ""


@router.post("/jobs/{sid}/report/letter")
def rewrite_letter(request: Request, sid: str) -> Response:
    """Write only the cover letter again; the CV and the fit report stay."""
    session = get_session(request, sid)
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    run = session.run if session is not None else None
    if session is None or session.jd is None or run is None or session.options is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    if profile is None:
        return RedirectResponse(f"/jobs/{sid}/options", status_code=303)
    try:
        llm = llm_for(request)
        if llm is None:
            raise ProfileValidationError("This needs an AI model. Turn one on under Settings.")
        inputs = collect_answers(AnswersLog(store.answers_path), session.answers)
        session.progress = []
        done = rewrite_letters(
            settings, _with_session_skills(profile, session), session.jd, session.options, llm,
            run.application, answers=inputs.answers, registry=_registry(request),
            on_progress=session.progress.append,
        )  # fmt: skip
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}/report")
    old = {w for r in run.runs if r.letter for w in r.letter.warnings}
    kept_notes = [w for w in run.warnings if w.removeprefix("DE: ").removeprefix("EN: ") not in old]
    run.warnings = [*(kept_notes if run.runs else []), *done.warnings]
    for r in run.runs:
        r.letter = done.letters.get(r.lang, r.letter)
        r.letter_fit = done.fits.get(r.lang, r.letter_fit)
    letters = [p for p in run.files.archive if p.suffix == ".pdf" and "CoverLetter" in p.name]
    kept = [p for p in run.files.archive if p not in letters or p.is_file()]
    run.files.archive = [*kept, *(p for p in done.files.archive if p not in kept)]
    fresh = [p for p in done.files.upload_ready if p not in run.files.upload_ready]
    run.files.upload_ready += fresh
    run.files.needs_edit = []
    return RedirectResponse(f"/jobs/{sid}/report", status_code=303)


@router.post("/jobs/{sid}/report/note")
def apply_note(request: Request, sid: str, lang: str = Form(""), note: int = Form(-1)) -> Response:
    """Put a reviewer's proposed wording into the documents, after the same checks they passed."""
    session = get_session(request, sid)
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    run = session.run if session is not None else None
    if session is None or session.jd is None or run is None or session.options is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    if profile is None:
        return RedirectResponse(f"/jobs/{sid}/options", status_code=303)
    try:
        if lang not in ("de", "en"):
            raise ProfileValidationError("That note is no longer there. Open the report again.")
        inputs = collect_answers(AnswersLog(store.answers_path), session.answers)
        session.progress = []
        session.run = apply_review_note(
            settings, _with_session_skills(profile, session), session.jd, session.options,
            llm_for(request) if session.use_ai else None, run,
            lang,  # type: ignore[arg-type]
            note,
            answers=inputs.answers, answer_keys=inputs.answer_keys, known_gaps=inputs.known_gaps,
            registry=_registry(request), on_progress=session.progress.append,
        )  # fmt: skip
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}/report")
    return RedirectResponse(f"/jobs/{sid}/report", status_code=303)


@router.post("/jobs/{sid}/report/skill")
def add_missing_skills(
    request: Request,
    sid: str,
    name: list[str] = Form([]),
    years: list[str] = Form([]),
    level: list[str] = Form([]),
    category: list[str] = Form([]),
    scope: list[str] = Form([]),
    have: list[str] = Form([]),
) -> Response:
    """Skills the report lists as missing that the user has: add the ticked ones, redo the run once.

    The fields are parallel lists, one entry per listed keyword; `have` names the ticked ones."""
    session = get_session(request, sid)
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    run = session.run if session is not None else None
    if session is None or session.jd is None or run is None or session.options is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    if profile is None or run.moment is None:
        return RedirectResponse(f"/jobs/{sid}/options", status_code=303)
    try:
        chosen: list[tuple[Skill, bool]] = []
        for i, keyword in enumerate(name):
            if keyword not in have:
                continue
            try:
                skill = _skill_from_form(keyword, _at(years, i), _at(level, i), _at(category, i))
            except ProfileValidationError as exc:
                raise ProfileValidationError(f"{keyword}: {exc.user_message}") from exc
            chosen.append((skill, _at(scope, i) == "profile"))
        if not chosen:
            raise ProfileValidationError("Tick the keywords you have, then add them.")
        skills = list(profile.skills)
        for skill, to_profile in chosen:
            key = skill.name.casefold()
            session.extra_skills = [s for s in session.extra_skills if s.name.casefold() != key]
            if not to_profile:
                session.extra_skills.append(skill)
            elif any(s.name.casefold() == key for s in skills):
                skills = [skill if s.name.casefold() == key else s for s in skills]
            else:
                skills.append(skill)
        if any(to_profile for _, to_profile in chosen):
            profile = profile.model_copy(update={"skills": skills})
            ProfileService(store, settings).commit(profile, confirm=True)
        inputs = collect_answers(AnswersLog(store.answers_path), session.answers)
        moment = run.moment
        session.progress = []
        result = run_application(
            settings, _with_session_skills(profile, session), session.jd, session.options,
            llm_for(request) if session.use_ai else None,
            answers=inputs.answers, answer_keys=inputs.answer_keys, known_gaps=inputs.known_gaps,
            registry=_registry(request), now=lambda: moment, on_progress=session.progress.append,
        )  # fmt: skip
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}/report")
    session.run = result
    save_draft(request, sid, session)
    return RedirectResponse(f"/jobs/{sid}/report", status_code=303)


@router.post("/jobs/{sid}/report/question")
def add_question(
    request: Request,
    sid: str,
    question: list[str] = Form([]),
    limit: list[str] = Form([]),
    notes: list[str] = Form([]),
) -> Response:
    """Write answers to one or more form questions (in one AI call) and save in this job's folder."""
    session = get_session(request, sid)
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if session is None or session.jd is None or session.run is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    if profile is None:
        return RedirectResponse(f"/jobs/{sid}/options", status_code=303)
    try:
        count = max(len(question), len(limit), len(notes), 1)
        specs: list[QuestionSpec] = []
        for i in range(count):
            q = _at(question, i)
            lim = _at(limit, i)
            nt = _at(notes, i)
            if not (q.strip() or lim.strip() or nt.strip()) and count > 1:
                continue
            specs.append(QuestionSpec(q.strip(), parse_limit(lim), nt.strip()))
        llm = llm_for(request)
        inputs = collect_answers(AnswersLog(store.answers_path), session.answers)
        results = write_answers_batch(
            _with_session_skills(profile, session),
            session.jd,
            GuardedLlmClient(llm, profile) if llm is not None else None,
            specs,
            answers=inputs.answers,
        )
        profile_name = ProfileRegistry(settings.data_dir).active().name
        sheet_store = AnswerSheetStore(session.run.files.archive_dir)
        saved_list = sheet_store.add_many(
            [
                SavedAnswer(
                    id="",
                    question=res.question,
                    text=res.text,
                    limit=res.limit,
                    lang=res.lang,
                    profile=profile_name,
                    notes=spec.notes,
                    warnings=res.warnings,
                )
                for res, spec in zip(results, specs, strict=True)
            ],
            company=session.jd.company,
            role=session.jd.role_title,
            application_id=session.run.application.id,
        )
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}/report")
    return RedirectResponse(f"/jobs/{sid}/report#qa-{saved_list[-1].id}", status_code=303)


@router.post("/jobs/{sid}/report/question/regenerate")
def regenerate_question(
    request: Request,
    sid: str,
    answer_id: str = Form(""),
    limit: str = Form(""),
    limit_set: str = Form(""),
) -> Response:
    """Regenerate one saved question answer or all saved answers for this job in place."""
    session = get_session(request, sid)
    settings = request.app.state.settings
    store = ProfileStore(settings.profile_dir)
    profile = store.load()
    if session is None or session.jd is None or session.run is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    if profile is None:
        return RedirectResponse(f"/jobs/{sid}/options", status_code=303)
    cleaned_id = answer_id.strip() or None
    try:
        target = AnswerTarget(
            folder=session.run.files.archive_dir,
            company=session.jd.company,
            role=session.jd.role_title,
            jd=session.jd,
            application=session.run.application,
        )
        update_limit = cleaned_id is not None and (bool(limit_set) or bool(limit.strip()))
        parsed_limit = parse_limit(limit) if update_limit else None
        llm = llm_for(request)
        inputs = collect_answers(AnswersLog(store.answers_path), session.answers)
        regenerate_answers(
            target,
            _with_session_skills(profile, session),
            GuardedLlmClient(llm, profile) if llm is not None else None,
            answer_id=cleaned_id,
            limit=parsed_limit,
            update_limit=update_limit,
            answers=inputs.answers,
            profile_name=ProfileRegistry(settings.data_dir).active().name,
        )
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}/report")
    anchor = f"qa-{cleaned_id}" if cleaned_id is not None else "questions"
    return RedirectResponse(f"/jobs/{sid}/report#{anchor}", status_code=303)


@router.post("/jobs/{sid}/report/question/{item}/edit")
def edit_question(request: Request, sid: str, item: str, text: str = Form("")) -> Response:
    session = get_session(request, sid)
    if session is None or session.run is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    try:
        AnswerSheetStore(session.run.files.archive_dir).update_text(item, text)
    except TailrdError as exc:
        return job_error(request, exc, f"/jobs/{sid}/report")
    return RedirectResponse(f"/jobs/{sid}/report#qa-{item}", status_code=303)


@router.post("/jobs/{sid}/report/question/{item}/delete")
def remove_question(request: Request, sid: str, item: str) -> Response:
    session = get_session(request, sid)
    if session is not None and session.run is not None:
        sheet_store = AnswerSheetStore(session.run.files.archive_dir)
        if not sheet_store.delete(item) and item.isdigit():
            saved = sheet_store.load().answers
            idx = int(item)
            if 0 <= idx < len(saved):
                sheet_store.delete(saved[idx].id)
    return RedirectResponse(f"/jobs/{sid}/report#questions", status_code=303)


@router.get("/jobs/{sid}/progress")
async def progress(request: Request, sid: str) -> Response:
    """Steps the running generation has reached, so the page can show real progress."""
    session = job_sessions(request).get(sid)
    return JSONResponse({"steps": list(session.progress) if session is not None else []})


@router.get("/jobs/{sid}/report", response_class=HTMLResponse)
async def report(request: Request, sid: str) -> Response:
    session = get_session(request, sid)
    if session is None or session.run is None or session.jd is None:
        return RedirectResponse(f"/jobs/{sid}", status_code=303)
    run = session.run
    items: list[tuple[str, Analysis]] = list(run.analyses.items())
    # Identical reports (same scores and steps) are shown once, labelled for both languages.
    if len(items) > 1 and all(a == items[0][1] for _, a in items):
        items = [(" and ".join(lang.upper() for lang, _ in items), items[0][1])]
    else:
        items = [(lang.upper(), a) for lang, a in items]
    files = [(i, p.name) for i, p in enumerate(run.files.archive) if p.suffix in MEDIA_TYPES]
    profile = ProfileStore(request.app.state.settings.profile_dir).load()
    categories = sorted({s.category for s in profile.skills if s.category}) if profile else []
    similar_apps = (
        hints_for(
            request.app.state.settings, profile, session.jd, [], run.application.id
        ).applications
        if profile is not None
        else []
    )
    questions = AnswerSheetStore(run.files.archive_dir).load().answers
    ctx = {
        "sid": sid,
        "similar_apps": similar_apps,
        "skill_categories": categories,
        "questions": questions,
        "ai_ready": llm_for(request) is not None,
        "skill_levels": ch.SKILL_LEVEL,
        "extra_skills": [s.name for s in session.extra_skills],
        "jd": session.jd,
        "run": run,
        "match_note": DISCLAIMER,
        "analyses": items,
        "files": files,
        "archive_dir": str(run.files.archive_dir),
        "link": str(run.link) if run.link else "",
        "upload_ready": [p.name for p in run.files.upload_ready],
        "needs_edit": [p.name for p in run.files.needs_edit],
        "has_letter": any("CoverLetter" in p.name for p in run.files.archive),
        "output_dir": str(request.app.state.settings.effective_output_dir.resolve()),
        "company_dir": str(run.files.archive_dir.parent.resolve()),
    }
    return render_job_page(request, "jobs_report.html", ctx)


@router.get("/jobs/{sid}/files/{index}")
async def pdf_file(request: Request, sid: str, index: int) -> Response:
    session = get_session(request, sid)
    if session is None or session.run is None:
        return Response(status_code=404)
    paths = session.run.files.archive
    if not 0 <= index < len(paths) or paths[index].suffix not in MEDIA_TYPES:
        return Response(status_code=404)
    return FileResponse(
        paths[index],
        media_type=MEDIA_TYPES[paths[index].suffix],
        headers={"Cache-Control": "no-store"},
    )
