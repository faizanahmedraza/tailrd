"""What the MCP tools do, as plain functions over the existing services.

No `mcp` import here, so this module is testable without the extra. Every result is passed through
`guard_output` because MCP results go into the host's model context (for example Claude): the same
allow-list as an LLM payload applies. Contact details, photo, signature and personal fields are
never returned. Generated file names carry the candidate's name, so only folder paths and document
kinds are returned, never file names.
"""

from __future__ import annotations

import functools
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Concatenate, Literal, ParamSpec, TypeVar

from pydantic import BaseModel, Field

from tailrd.ai_status import ai_status
from tailrd.apply import build_preview, collect_answers, make_options, saved_job
from tailrd.config import Settings
from tailrd.errors import PrivacyViolationError, ProfileValidationError, TailrdError
from tailrd.essays.service import (
    AnswerTarget,
    find_tracker_matches,
    list_sheets,
    target_for_application,
    target_for_folder,
    target_for_job,
    write_batch_and_save,
    write_email_and_save,
)
from tailrd.essays.store import SavedAnswer
from tailrd.gaps.detector import detect_gaps
from tailrd.gaps.service import AnswerChoice, record_for_draft
from tailrd.generate.answer_writer import QuestionSpec, check_limit
from tailrd.jd.check import check_job as run_job_check
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.jd.dupes import find_duplicate
from tailrd.jd.extractor import ExtractResult, complete_jd, extract_jd, posting_text
from tailrd.jd.intake import get_job_text
from tailrd.llm.agent import AgentDesk, AgentLlmClient, TextNeeded
from tailrd.llm.base import LlmClient, LlmRequest, Task
from tailrd.llm.factory import try_create_client
from tailrd.llm.payload import (
    GuardedLlmClient,
    build_ledger,
    check_request,
    redact_personal,
)
from tailrd.models.application import Application, Status
from tailrd.models.documents import DocumentRef, EmailKind, RunSummary
from tailrd.models.gaps import Gap
from tailrd.models.profile import Profile
from tailrd.pipeline import (
    RendererFactory,
    _default_renderer,
    assets_for,
    engine_for,
    rewrite_letters,
    run_application,
    summarize_run,
)
from tailrd.profile.answers import AnswersLog
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.rag.evidence import make_selector
from tailrd.rag.similar import Hints, hints_for
from tailrd.render.engine import TemplateRegistry
from tailrd.search.models import SearchPreferences, SearchRun
from tailrd.search.service import ensure_job_search_ready, run_job_search
from tailrd.search.store import SearchPreferencesStore
from tailrd.tracker.lookup import check_companies
from tailrd.tracker.repo import TrackerRepo
from tailrd.tracker.shared import blocked_reason, check_may_apply, job_of

if TYPE_CHECKING:
    from tailrd.graph.flow import JobFlow

M = TypeVar("M", bound=BaseModel)
P = ParamSpec("P")
R = TypeVar("R")
Writer = Literal["tailrd", "agent"]
LanguageChoice = Literal["auto", "de", "en", "both"]
REDACTED = "[kept private]"
NO_BUDGET = 10**9


# ---- output models ---------------------------------------------------------------------------

LIST_PAGE = 50  # agents refuse a result that is too long, as hundreds of applications are


class LedgerItem(BaseModel):
    id: str
    text: str


class ProfileSummary(BaseModel):
    profile: str
    facts: list[LedgerItem]
    has_photo: bool = Field(False, description="A photo is stored (the image is never shared)")
    has_signature: bool = Field(
        False, description="A signature is stored (the image is never shared)"
    )
    fixed: bool = Field(
        False,
        description="This session is fixed to this profile: it cannot switch, and fills portals "
        "in the playwright browser, never in the user's own Chrome",
    )
    note: str = "Name, contact details, photo, signature and personal fields are never shared."


SwitchMode = Literal["complete", "profile_only"]


class ProfileItem(BaseModel):
    id: str
    name: str
    active: bool


class QuestionOut(BaseModel):
    key: str
    text: str
    kind: str
    required: bool
    similar_answer: str | None = Field(
        None, description="The user's earlier answer to a similar question; offer it, never assume"
    )


class JobAnalysis(BaseModel):
    draft_id: str
    company: str
    role_title: str
    location: str | None
    source_url: str | None = Field(None, description="Link to the posting, if read from one")
    language: str
    seniority: str
    must_have: list[str]
    nice_to_have: list[str]
    keywords: list[str]
    missing: list[str] = Field(description="Fields to supply with complete_job before going on")
    no_photo_requested: bool = Field(
        False, description="The posting asks for no photo; the CV then never gets one"
    )
    questions: list[QuestionOut]
    duplicate_of: int | None = Field(None, description="Tracker id of an earlier application")
    similar_applications: list[str] = Field(
        default_factory=list, description="Earlier applications to similar jobs (information only)"
    )
    warnings: list[str]
    injection_flags: list[str]
    resumed: bool = False


class AnswerIn(BaseModel):
    key: str = Field(description="Question key from analyse_job")
    answer: str = ""
    skip: bool = False
    save_to_profile: bool = Field(
        False, description="Keep for future jobs. Tailrd asks the user to confirm first."
    )


class AnswersOut(BaseModel):
    answered: list[str]
    skipped: list[str]
    saved_to_profile: list[str]
    not_saved: list[str] = Field(default_factory=list, description="Save refused or not confirmed")
    unknown_keys: list[str] = Field(default_factory=list)


DocumentOut = DocumentRef
GenerationOut = RunSummary


class ApplicationOut(BaseModel):
    id: int | None
    company: str
    role: str
    status: str
    applied_on: date | None
    follow_up_on: date | None
    notes: str
    job_url: str = ""
    found_on: str = ""
    salary_given: str = ""
    files_sent: int = Field(0, description="Number of files recorded as sent (names stay local)")
    cv_version: str = ""


class ApplicationPage(BaseModel):
    total: int = Field(description="All applications that match, on every page")
    page: int
    pages: int
    applications: list[ApplicationOut]


class CompanyCheckOut(BaseModel):
    company: str
    already_applied: bool
    has_draft: bool
    applications: list[ApplicationOut]
    similar: list[ApplicationOut]


class LayoutOut(BaseModel):
    kind: str
    id: str
    name: str
    languages: list[str]
    description: str


class TextOut(BaseModel):
    text: str


# ---- context ---------------------------------------------------------------------------------


def ready_llm(settings: Settings) -> LlmClient | None:
    """The configured model when it can answer, else None (same rule as the web UI)."""
    if settings.llm_provider == "ollama" and not ai_status(settings).ready:
        return None
    client, _reason = try_create_client(settings)
    return client


@dataclass
class McpContext:
    settings: Settings
    llm: Callable[[Settings], LlmClient | None] = ready_llm
    registry: TemplateRegistry = field(default_factory=TemplateRegistry)
    renderer_factory: RendererFactory = _default_renderer
    today: Callable[[], date] = date.today
    job_search: Callable[..., SearchRun] = run_job_search
    writer: Writer | None = None  # chosen with use_writer; None follows the setting
    desk: AgentDesk = field(default_factory=AgentDesk)
    agent_run: bool = False  # set on the copy that `agent_writes` hands to a tool

    @property
    def drafts(self) -> DraftStore:
        return DraftStore(self.settings.data_dir / "drafts")

    @property
    def tracker(self) -> TrackerRepo:
        return TrackerRepo(self.settings.data_dir / "tailrd.db")

    @property
    def store(self) -> ProfileStore:
        return ProfileStore(self.settings.profile_dir)

    def profile(self) -> Profile:
        profile = self.store.load()
        if profile is None:
            raise ProfileValidationError(
                "No profile yet. Import a CV first: tailrd profile import <file>"
            )
        return profile

    def profile_or_none(self) -> Profile | None:
        return self.store.load()


def agent_writes(
    fn: Callable[Concatenate[McpContext, P], R],
) -> Callable[Concatenate[McpContext, P], R]:
    """Let the connected agent write this tool's text when the user chose that."""

    @functools.wraps(fn)
    def wrapper(ctx: McpContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
        if (ctx.writer or ctx.settings.mcp_writer) != "agent":
            return fn(ctx, *args, **kwargs)
        client = AgentLlmClient(ctx.desk)
        # Classic engine: a paused run repeats from the start, so it needs no checkpoint.
        # The fact budget protects small Ollama contexts and does not apply to the agent.
        settings = ctx.settings.model_copy(
            update={
                "engine": "classic",
                "rag_budget_chars": ctx.settings.rag_budget_chars or NO_BUDGET,
            }
        )
        run = replace(ctx, settings=settings, llm=lambda _s: client, agent_run=True)
        try:
            result = fn(run, *args, **kwargs)
        except TextNeeded:
            raise
        except Exception:
            client.finish()  # the same text would fail again
            raise
        client.finish()
        return result

    return wrapper


def _job_text(ctx: McpContext, text: str, url: str) -> tuple[str, str | None]:
    """The posting. A paused run reads it once: a page that changes would never match its reply."""
    if ctx.agent_run and (text, url) in ctx.desk.pages:
        return ctx.desk.pages[(text, url)]
    found = get_job_text(text or None, url or None, proxy=ctx.settings.http_proxy)
    if ctx.agent_run:
        ctx.desk.pages[(text, url)] = found
    return found


# ---- privacy ---------------------------------------------------------------------------------


def guard_output(result: M, profile: Profile | None) -> M:
    """Redact personal values from every string in a result, then prove nothing is left."""
    if profile is None:
        return result
    raw = result.model_dump_json()
    cleaned = type(result).model_validate_json(
        redact_personal(raw, profile, REDACTED) if raw else raw,
    )
    check_request(LlmRequest(system="", user=cleaned.model_dump_json()), profile)
    return cleaned


# ---- helpers ---------------------------------------------------------------------------------


def _setting_or_none(value: str) -> str | None:
    return value if value and value != "auto" else None


def _load_draft(ctx: McpContext, draft_id: str) -> DraftRecord:
    record = ctx.drafts.load(draft_id)
    if record is None:
        raise ProfileValidationError("That job was not found. Read it again with analyse_job.")
    return record


def _open_gaps(ctx: McpContext, profile: Profile, record: DraftRecord) -> list[Gap]:
    if record.jd is None:
        return []
    log = AnswersLog(ctx.store.answers_path)
    handled = {r.question_key for r in record.answers}
    return [
        g
        for g in detect_gaps(
            profile, record.jd, log.answered(only_saved=True), log.known_gaps(), ctx.today()
        )
        if g.question.key not in handled
    ]


def _analysis_out(
    ctx: McpContext, record: DraftRecord, profile: Profile | None, *, resumed: bool = False
) -> JobAnalysis:
    jd = record.shown
    gaps = _open_gaps(ctx, profile, record) if profile is not None else []
    duplicate = find_duplicate(ctx.tracker, record.jd) if record.jd is not None else None
    hints = Hints({}, [])
    if profile is not None and record.jd is not None:
        hints = hints_for(
            ctx.settings, profile, record.jd, [(g.question.key, g.question.text) for g in gaps],
            duplicate.id if duplicate is not None else None,
        )  # fmt: skip
    return JobAnalysis(
        draft_id=record.id,
        company=jd.company,
        role_title=jd.role_title,
        location=jd.location,
        source_url=jd.source_url,
        language=jd.language,
        seniority=jd.seniority,
        must_have=[r.text for r in jd.must_have],
        nice_to_have=[r.text for r in jd.nice_to_have],
        keywords=list(jd.keywords),
        missing=[] if record.jd is not None else list(record.missing),
        no_photo_requested=jd.no_photo_requested,
        questions=[
            QuestionOut(
                key=g.question.key,
                text=g.question.text,
                kind=g.question.kind,
                required=g.required,
                similar_answer=(
                    hints.answers[g.question.key].answer
                    if g.question.key in hints.answers
                    else None
                ),
            )
            for g in gaps
        ],
        duplicate_of=duplicate.id if duplicate is not None else None,
        similar_applications=[a.label for a in hints.applications],
        warnings=list(record.warnings),
        injection_flags=list(record.injection_flags),
        resumed=resumed,
    )


def _app_out(app: Application) -> ApplicationOut:
    files = [f for f in app.files_sent.split(",") if f.strip()]
    return ApplicationOut(
        id=app.id,
        company=app.company,
        role=app.role,
        status=app.status,
        applied_on=app.applied_on,
        follow_up_on=app.follow_up_on,
        notes=app.notes,
        job_url=app.job_url,
        found_on=app.source,
        salary_given=app.salary,
        files_sent=len(files),
        cv_version=app.cv_version,
    )


# ---- tools -----------------------------------------------------------------------------------


def profile_summary(ctx: McpContext) -> ProfileSummary:
    profile = ctx.profile()
    saved = [
        (r.question, r.answer or "")
        for r in AnswersLog(ctx.store.answers_path).answered_records(only_saved=True)
    ]
    ledger = build_ledger(profile, saved)
    info = ProfileRegistry(ctx.settings.data_dir).active()
    assets = assets_for(profile, ctx.store)
    out = ProfileSummary(
        profile=info.name,
        facts=[LedgerItem(id=e.id, text=e.text) for e in ledger.entries],
        has_photo=assets.photo is not None,
        has_signature=assets.signature is not None,
        fixed=bool(ProfileRegistry(ctx.settings.data_dir).pinned),
    )
    return guard_output(out, profile)


def list_profiles(ctx: McpContext) -> list[ProfileItem]:
    reg = ProfileRegistry(ctx.settings.data_dir)
    active = reg.active_id
    shown = [reg.active()] if reg.pinned else reg.list()
    return [ProfileItem(id=p.id, name=p.name, active=p.id == active) for p in shown]


def use_profile(ctx: McpContext, profile_id: str, switch: SwitchMode) -> ProfileItem:
    registry = ProfileRegistry(ctx.settings.data_dir)
    info = registry.switch(profile_id, separate=switch == "complete")
    return ProfileItem(id=info.id, name=info.name, active=True)


class CheckLineOut(BaseModel):
    question: str
    state: Literal["ok", "check", "stop"] = Field(description="check: Tailrd cannot tell; look")
    note: str


class JobCheckOut(BaseModel):
    go: bool
    verdict: str
    lines: list[CheckLineOut]


def check_job(
    ctx: McpContext, text: str = "", url: str = "", company: str = "", role_title: str = ""
) -> JobCheckOut:
    job_text, source_url = get_job_text(text or None, url or None, proxy=ctx.settings.http_proxy)
    jd = extract_jd(job_text, None, source_url=source_url).jd
    known = {"company": company.strip(), "role_title": role_title.strip()}
    jd = jd.model_copy(update={k: v for k, v in known.items() if v})
    profile = ctx.profile_or_none()
    done = run_job_check(
        jd, profile, ctx.tracker, ctx.today(), proxy=ctx.settings.http_proxy,
        blocked=blocked_reason(ctx.settings, job_of(jd)),
    )  # fmt: skip
    lines = [CheckLineOut(question=x.question, state=x.state, note=x.note) for x in done.lines]
    return guard_output(JobCheckOut(go=done.go, verdict=done.verdict, lines=lines), profile)


@agent_writes
def analyse_job(ctx: McpContext, text: str = "", url: str = "", use_ai: bool = True) -> JobAnalysis:
    settings = ctx.settings
    job_text, source_url = _job_text(ctx, text, url)
    result = extract_jd(job_text, ctx.llm(settings) if use_ai else None, source_url=source_url)
    profile = ctx.profile_or_none()
    same = ctx.drafts.find_same(result.jd)
    if same is not None:  # the same job again: continue its draft, as the web UI does
        if same.generated:
            same.generated = False
            ctx.drafts.save(same)
        return guard_output(_analysis_out(ctx, same, profile, resumed=True), profile)
    record = DraftRecord(
        id=secrets.token_urlsafe(8),
        source=result.source,
        result_jd=result.jd,
        jd=None if result.missing else result.jd,
        missing=result.missing,
        warnings=result.warnings,
        injection_flags=result.injection_flags,
    )
    ctx.drafts.save(record)
    return guard_output(_analysis_out(ctx, record, profile), profile)


def complete_job(
    ctx: McpContext, draft_id: str, company: str = "", role_title: str = ""
) -> JobAnalysis:
    record = _load_draft(ctx, draft_id)
    result = ExtractResult(
        record.result_jd, record.source, record.missing, record.warnings, record.injection_flags
    )
    record.jd = complete_jd(result, company=company or None, role_title=role_title or None)
    ctx.drafts.save(record)
    profile = ctx.profile_or_none()
    return guard_output(_analysis_out(ctx, record, profile), profile)


def _choices(
    answers: list[AnswerIn], known: set[str], save_allowed: set[str]
) -> list[AnswerChoice]:
    return [
        AnswerChoice(a.key, a.answer, skip=a.skip, save=a.save_to_profile and a.key in save_allowed)
        for a in answers
        if a.key in known
    ]


def _flow(ctx: McpContext) -> JobFlow | None:
    """The checkpointed LangGraph job flow when that engine is active, else None."""
    if engine_for(ctx.settings) != "graph":
        return None
    from tailrd.graph.flow import FlowContext, JobFlow

    return JobFlow(
        FlowContext(ctx.settings, ctx.llm, ctx.registry, ctx.renderer_factory, ctx.today)
    )


def answer_gaps(
    ctx: McpContext, draft_id: str, answers: list[AnswerIn], save_allowed: set[str]
) -> AnswersOut:
    """Record answers. Only keys in `save_allowed` (confirmed by the user) go into the profile."""
    record = _load_draft(ctx, draft_id)
    profile = ctx.profile()
    if record.jd is None:
        raise ProfileValidationError("Supply the company and job title first (complete_job).")
    flow = _flow(ctx)
    if flow is not None:  # LangGraph: resume the draft's checkpointed flow at the questions
        status = flow.start(draft_id)
        known = {q.key for q in status.questions}
        records = flow.answer(draft_id, _choices(answers, known, save_allowed)).recorded
    else:
        gaps = _open_gaps(ctx, profile, record)
        known = {g.question.key for g in gaps}
        records = record_for_draft(
            ctx.drafts, ctx.store, record, gaps, _choices(answers, known, save_allowed)
        )
    out = AnswersOut(
        answered=[r.question_key for r in records if r.status == "answered"],
        skipped=[r.question_key for r in records if r.status != "answered"],
        saved_to_profile=[r.question_key for r in records if r.save_to_profile],
        not_saved=[
            a.key
            for a in answers
            if a.save_to_profile and a.key not in save_allowed and a.key in known
        ],
        unknown_keys=[a.key for a in answers if a.key not in known],
    )
    return guard_output(out, profile)


def preview_payload(
    ctx: McpContext, draft_id: str, language: LanguageChoice = "auto", include_letter: bool = True
) -> TextOut:
    record = _load_draft(ctx, draft_id)
    profile = ctx.profile()
    if record.jd is None:
        raise ProfileValidationError("Supply the company and job title first (complete_job).")
    options = make_options(
        profile, record.jd, ctx.registry, assets_for(profile, ctx.store), ctx.today(),
        language=language, letter=include_letter,
    )  # fmt: skip
    inputs = collect_answers(AnswersLog(ctx.store.answers_path), record.answers)
    selector = make_selector(ctx.settings, profile, ctx.store)
    text, _requests = build_preview(profile, record.jd, options, inputs.answers, selector)
    return guard_output(TextOut(text=text), profile)


@agent_writes
def generate_application(
    ctx: McpContext,
    draft_id: str,
    language: LanguageChoice = "auto",
    layout: str = "",
    letter_layout: str = "",
    one_page: bool = False,
    docx: bool = True,
    include_letter: bool = True,
    use_ai: bool = True,
    review: bool | None = None,
    photo: bool | None = None,
    signature: bool | None = None,
) -> GenerationOut:
    record = _load_draft(ctx, draft_id)
    profile = ctx.profile()
    if record.jd is None:
        raise ProfileValidationError("Supply the company and job title first (complete_job).")
    settings = ctx.settings
    if photo and record.jd.no_photo_requested:  # the employer's "no photo" wins
        photo = False
    options = make_options(
        profile, record.jd, ctx.registry, assets_for(profile, ctx.store), ctx.today(),
        language=language,
        layout=layout or _setting_or_none(settings.default_layout),
        letter_layout=letter_layout or _setting_or_none(settings.default_letter_layout),
        photo=photo, signature=signature,
        docx=docx, cv_one_page=one_page, letter=include_letter, cv_mode=settings.cv_mode,
        font_family=settings.doc_font, line_spacing=settings.doc_line_spacing,
        font_size=settings.doc_font_size or None,
        review=use_ai and (settings.review_panel if review is None else review),
    )  # fmt: skip
    flow = _flow(ctx)
    if flow is not None:  # LangGraph: resume the draft's flow at the options and run it
        summary = flow.generate(draft_id, options, use_ai).summary
        if summary is None:  # pragma: no cover - generate always ends with a summary
            raise ProfileValidationError("The run did not finish.")
        return guard_output(summary, profile)
    inputs = collect_answers(AnswersLog(ctx.store.answers_path), record.answers)
    result = run_application(
        settings, profile, record.jd, options, ctx.llm(settings) if use_ai else None,
        answers=inputs.answers, answer_keys=inputs.answer_keys, known_gaps=inputs.known_gaps,
        registry=ctx.registry, renderer_factory=ctx.renderer_factory,
    )  # fmt: skip
    record.generated = True
    ctx.drafts.save(record)
    out = summarize_run(result, settings, options)
    return guard_output(out, profile)


class LetterOut(BaseModel):
    documents: list[DocumentRef]
    text: dict[str, str] = Field(description="The new letter per language, to read before sending")
    warnings: list[str]


@agent_writes
def rewrite_cover_letter(
    ctx: McpContext,
    application_id: int,
    language: LanguageChoice = "auto",
    letter_layout: str = "",
    signature: bool | None = None,
    docx: bool = True,
) -> LetterOut:
    """Write only the letter of an application again; its CV and fit report stay."""
    app = ctx.tracker.get(application_id)
    if app is None:
        raise ProfileValidationError("That application does not exist.")
    settings, profile = ctx.settings, ctx.profile()
    llm = ctx.llm(settings)
    if llm is None:
        raise ProfileValidationError("Writing the letter again needs an AI model.")
    jd, records = saved_job(settings, app)
    options = make_options(
        profile, jd, ctx.registry, assets_for(profile, ctx.store), ctx.today(),
        letter_layout=letter_layout or _setting_or_none(settings.default_letter_layout),
        signature=signature, docx=docx,
        font_family=settings.doc_font, line_spacing=settings.doc_line_spacing,
        font_size=settings.doc_font_size or None,
    )  # fmt: skip
    done = rewrite_letters(
        settings, profile, jd, options, llm, app, language=language,
        answers=collect_answers(AnswersLog(ctx.store.answers_path), records).answers,
        registry=ctx.registry, renderer_factory=ctx.renderer_factory,
    )  # fmt: skip
    out = LetterOut(
        documents=[
            DocumentRef(kind="letter", language=lang, format=fmt)
            for lang in done.letters
            for fmt in (["pdf", "docx"] if docx else ["pdf"])
        ],
        text={lang: "\n\n".join(r.letter.paragraphs) for lang, r in done.letters.items()},
        warnings=done.warnings,
    )
    return guard_output(out, profile)


def fit_report(ctx: McpContext, application_id: int, language: str = "") -> TextOut:
    app = ctx.tracker.get(application_id)
    if app is None or not app.run_dir:
        raise ProfileValidationError("No generated documents for that application.")
    run_dir = Path(app.run_dir)
    names = [f"analysis_{language.upper()}.md"] if language else []
    names += ["analysis.md", "analysis_EN.md", "analysis_DE.md"]
    for name in names:
        path = run_dir / name
        if path.is_file():
            return guard_output(
                TextOut(text=path.read_text(encoding="utf-8")), ctx.profile_or_none()
            )
    raise ProfileValidationError("The report file for that application is missing.")


def open_jobs(ctx: McpContext) -> list[JobAnalysis]:
    profile = ctx.profile_or_none()
    records = ctx.drafts.list_open(ctx.tracker.list_all())
    return [guard_output(_analysis_out(ctx, r, profile), profile) for r in reversed(records)]


def tracker_list(ctx: McpContext, status: Status | None = None, page: int = 1) -> ApplicationPage:
    found = ctx.tracker.list_all(status)
    pages = max(1, -(-len(found) // LIST_PAGE))
    page = min(max(page, 1), pages)
    shown = found[(page - 1) * LIST_PAGE : page * LIST_PAGE]
    out = ApplicationPage(
        total=len(found), page=page, pages=pages, applications=[_app_out(a) for a in shown]
    )
    return guard_output(out, ctx.profile_or_none())


def tracker_check_companies(ctx: McpContext, companies: list[str]) -> list[CompanyCheckOut]:
    profile = ctx.profile_or_none()
    results = check_companies(ctx.tracker.list_all(), companies)
    return [
        guard_output(
            CompanyCheckOut(
                company=r.query,
                already_applied=r.already_applied,
                has_draft=r.has_draft,
                applications=[_app_out(a) for a in r.applications],
                similar=[_app_out(a) for a in r.similar],
            ),
            profile,
        )
        for r in results
    ]


def tracker_due(ctx: McpContext) -> list[ApplicationOut]:
    profile = ctx.profile_or_none()
    return [guard_output(_app_out(a), profile) for a in ctx.tracker.due(ctx.today())]


def tracker_set_status(
    ctx: McpContext,
    application_id: int,
    status: Status,
    note: str | None = None,
    follow_up_on: date | None = None,
    *,
    job_url: str | None = None,
    found_on: str | None = None,
    salary_given: str | None = None,
    files_sent: list[str] | None = None,
) -> ApplicationOut:
    if current := ctx.tracker.get(application_id):
        check_may_apply(ctx.settings, current, status)
    ctx.tracker.set_details(
        application_id, job_url=job_url, source=found_on, salary=salary_given,
        files_sent=None if files_sent is None else ", ".join(Path(f).name for f in files_sent),
    )  # fmt: skip
    app = ctx.tracker.set_status(application_id, status, ctx.today(), note, follow_up_on)
    if app is None:
        raise ProfileValidationError("That application does not exist.")
    return guard_output(_app_out(app), ctx.profile_or_none())


def list_layouts(ctx: McpContext) -> list[LayoutOut]:
    return [
        LayoutOut(
            kind=kind, id=m.id, name=m.name, languages=list(m.languages), description=m.description
        )
        for kind in ("cv", "letter")
        for m in ctx.registry.list(kind)
    ]


def error_text(exc: TailrdError | PrivacyViolationError) -> str:
    return exc.user_message


# ---- job search --------------------------------------------------------------------------------


class JobHit(BaseModel):
    url: str
    company: str
    role_title: str
    location: str | None = None
    remote: str | None = None
    posted: str | None = Field(None, description="Posting date (ISO), when known")
    verification: str
    already_tracked_id: int | None = Field(None, description="Tracker id if already applied")


class JobSearchOut(BaseModel):
    preference_name: str
    results: list[JobHit]
    unverified: int = Field(description="Links that could not be checked; not listed")
    warnings: list[str]


def search_jobs(
    ctx: McpContext,
    roles: list[str] | None = None,
    keywords: list[str] | None = None,
    locations: list[str] | None = None,
    preference_name: str = "",
) -> JobSearchOut:
    """Live web search for verified postings. Needs a remote AI model with job search enabled."""
    settings = ctx.settings
    ensure_job_search_ready(settings)
    if roles or keywords:
        prefs = SearchPreferences(
            name=preference_name or "MCP", roles=roles or [], keywords=keywords or [],
            locations=locations or [],
        )  # fmt: skip
    else:
        saved = SearchPreferencesStore(ProfileRegistry(settings.data_dir).search_prefs_path()).get(
            preference_name or None
        )
        if saved is None:
            raise ProfileValidationError(
                "No saved search preferences. Pass roles or keywords, or save preferences in "
                "Tailrd first."
            )
        prefs = saved
    run = ctx.job_search(prefs, settings, tracker_repo=ctx.tracker)
    out = JobSearchOut(
        preference_name=run.preference_name,
        results=[
            JobHit(
                url=j.url, company=j.company, role_title=j.role_title, location=j.location,
                remote=j.remote, posted=j.posted_date.isoformat() if j.posted_date else None,
                verification=j.verification, already_tracked_id=j.already_tracked_id,
            )
            for j in run.results
        ],
        unverified=len(run.unverified),
        warnings=run.warnings,
    )  # fmt: skip
    return guard_output(out, ctx.profile_or_none())


# ---- open-ended application answers ------------------------------------------------------------


class SavedAnswerOut(BaseModel):
    id: str
    question: str
    text: str
    limit: int | None = None
    length: int
    lang: str
    profile: str = ""
    edited: bool = False
    warnings: list[str] = Field(default_factory=list)
    sent_text: str | None = Field(None, description="The text exactly as submitted, if recorded")


class SentAnswerIn(BaseModel):
    question: str
    answer: str


class QuestionIn(BaseModel):
    question: str
    limit: int | None = None
    notes: str = ""


class TrackerMatchOut(BaseModel):
    application: ApplicationOut
    kind: str
    label: str


class WrittenAnswerOut(BaseModel):
    status: Literal["written", "needs_tracker_choice"]
    company: str = ""
    role: str = ""
    application_id: int | None = None
    folder: str = Field(
        "", description="Relative folder under Tailrd's output directory (holds answers.json/md)"
    )
    answer: SavedAnswerOut | None = None
    answers: list[SavedAnswerOut] = Field(default_factory=list)
    tracker_matches: list[TrackerMatchOut] = Field(default_factory=list)
    note: str = ""


class AnswerSheetSummaryOut(BaseModel):
    company: str
    role: str
    folder: str
    count: int
    application_id: int | None = None
    status: str | None = None


class ApplicationAnswersOut(BaseModel):
    company: str = ""
    role: str = ""
    application_id: int | None = None
    folder: str = ""
    answers: list[SavedAnswerOut] = Field(default_factory=list)
    sheets: list[AnswerSheetSummaryOut] = Field(default_factory=list)


def _saved_out(a: SavedAnswer) -> SavedAnswerOut:
    return SavedAnswerOut(
        id=a.id,
        question=a.question,
        text=a.text,
        limit=a.limit,
        length=a.length,
        lang=a.lang,
        profile=a.profile,
        edited=a.edited,
        warnings=list(a.warnings),
        sent_text=a.sent_text,
    )


def _resolve_answer_target(
    ctx: McpContext, application_id: int | None, folder_ref: str
) -> AnswerTarget:
    if application_id is not None:
        found = ctx.tracker.get(application_id)
        if found is None:
            raise ProfileValidationError("That application is not in your tracker.")
        return target_for_application(ctx.settings, found)
    if folder_ref.strip():
        return target_for_folder(ctx.settings, folder_ref)
    raise ProfileValidationError("Pass application_id or folder_ref.")


@agent_writes
def write_application_answer(
    ctx: McpContext,
    question: str = "",
    *,
    questions: list[QuestionIn] | None = None,
    application_id: int | None = None,
    company: str = "",
    role: str = "",
    limit: int | None = None,
    notes: str = "",
    job_text: str = "",
    job_url: str = "",
    create_separate: bool = False,
) -> WrittenAnswerOut:
    """Write tailored answers to one or more open-ended questions (in 1 AI call) and save them in
    the job's folder.

    When company/role are passed without application_id and matching tracker applications exist
    (in any status), returns needs_tracker_choice with tracker_matches so the user can tie the
    answers to that application's folder or pass create_separate=True."""
    profile = ctx.profile()
    specs = (
        [QuestionSpec(q.question, q.limit, q.notes) for q in questions]
        if questions
        else [QuestionSpec(question, limit, notes)]
    )
    for spec in specs:
        check_limit(spec.limit)
    if application_id is not None:
        target = _resolve_answer_target(ctx, application_id, "")
    else:
        if not company.strip() or not role.strip():
            raise ProfileValidationError("Pass application_id, or both company and role.")
        matches = (
            [] if create_separate else find_tracker_matches(ctx.tracker.list_all(), company, role)
        )
        if matches:
            out = WrittenAnswerOut(
                status="needs_tracker_choice",
                company=company.strip(),
                role=role.strip(),
                tracker_matches=[
                    TrackerMatchOut(application=_app_out(m.application), kind=m.kind, label=m.label)
                    for m in matches
                ],
                note="Found matching application(s) in the tracker. Ask the user whether to tie "
                "the answers to one of them (pass application_id) or keep a separate folder "
                "(pass create_separate=True).",
            )
            return guard_output(out, profile)
        text, source = (
            _job_text(ctx, job_text, job_url) if job_text.strip() or job_url.strip() else ("", None)
        )
        target = target_for_job(ctx.settings, company, role, text, source)
    if not target.jd.raw_text.strip() and (job_text.strip() or job_url.strip()):
        text, source = _job_text(ctx, job_text, job_url)
        text = target.job_text = posting_text(text)
        target.jd = target.jd.model_copy(
            update={"raw_text": text, "source_url": source or target.jd.source_url}
        )
    llm = ctx.llm(ctx.settings)
    inputs = collect_answers(AnswersLog(ctx.store.answers_path))
    saved_list = write_batch_and_save(
        target,
        profile,
        GuardedLlmClient(llm, profile) if llm is not None else None,
        specs,
        answers=inputs.answers,
        profile_name=ProfileRegistry(ctx.settings.data_dir).active().name,
    )
    out_answers = [_saved_out(s) for s in saved_list]
    out = WrittenAnswerOut(
        status="written",
        company=target.company,
        role=target.role,
        application_id=target.application.id if target.application else None,
        folder=target.ref,
        answer=out_answers[0] if len(out_answers) == 1 else None,
        answers=out_answers,
        note="Saved as answers.json and answers.md in this job's folder (not in the database). "
        "Let the user review and edit before copying.",
    )
    return guard_output(out, profile)


def list_application_answers(
    ctx: McpContext, application_id: int | None = None, folder_ref: str = ""
) -> ApplicationAnswersOut:
    """List saved answers for one job folder, or list every job folder that holds saved answers."""
    profile = ctx.profile_or_none()
    if application_id is not None or folder_ref.strip():
        target = _resolve_answer_target(ctx, application_id, folder_ref)
        sheet = target.store.load()
        out = ApplicationAnswersOut(
            company=target.company,
            role=target.role,
            application_id=target.application.id if target.application else None,
            folder=target.ref,
            answers=[_saved_out(a) for a in sheet.answers],
        )
        return guard_output(out, profile)
    sheets = [
        AnswerSheetSummaryOut(
            company=s.company,
            role=s.role,
            folder=s.ref,
            count=s.count,
            application_id=s.application.id if s.application else None,
            status=s.application.status if s.application else None,
        )
        for s in list_sheets(ctx.settings)
    ]
    return guard_output(ApplicationAnswersOut(sheets=sheets), profile)


def update_application_answer(
    ctx: McpContext,
    answer_id: str,
    text: str,
    *,
    application_id: int | None = None,
    folder_ref: str = "",
) -> SavedAnswerOut:
    """Save the user's edited wording for an answer inside the job's folder."""
    target = _resolve_answer_target(ctx, application_id, folder_ref)
    updated = target.store.update_text(answer_id, text)
    return guard_output(_saved_out(updated), ctx.profile_or_none())


def record_sent_answers(
    ctx: McpContext, application_id: int, answers: list[SentAnswerIn]
) -> ApplicationAnswersOut:
    """Keep the form answers of an application exactly as they were submitted."""
    target = _resolve_answer_target(ctx, application_id, "")
    target.store.record_sent(
        [(a.question, a.answer) for a in answers],
        company=target.company, role=target.role, application_id=application_id,
    )  # fmt: skip
    return list_application_answers(ctx, application_id)


@agent_writes
def draft_email(
    ctx: McpContext, application_id: int, kind: EmailKind, recipient: str = "", notes: str = ""
) -> SavedAnswerOut:
    """Draft an email about an application and save it in the job's folder. Never sends it."""
    app = ctx.tracker.get(application_id)
    if app is None:
        raise ProfileValidationError("That application does not exist.")
    profile, llm = ctx.profile(), ctx.llm(ctx.settings)
    saved = write_email_and_save(
        target_for_application(ctx.settings, app), profile,
        GuardedLlmClient(llm, profile) if llm is not None else None, kind,
        recipient=recipient, notes=notes,
        answers=collect_answers(AnswersLog(ctx.store.answers_path)).answers,
        profile_name=ProfileRegistry(ctx.settings.data_dir).active().name,
    )  # fmt: skip
    return guard_output(_saved_out(saved), profile)


# ---- text written by the connected agent ---------------------------------------------------------


class WriterOut(BaseModel):
    writer: Writer
    tailrd_provider: str
    tailrd_writing_model: str = Field(description="Tailrd's own model for CV, letter, answers")
    tailrd_reading_model: str = Field(description="Tailrd's own model for reading postings and CVs")
    note: str


class WritingTaskOut(BaseModel):
    request_id: str
    task: Task = Field(description="extract: read and sort a text. write: write for the user")
    instructions: str
    material: str
    reply_schema: str = Field(description="JSON schema of the reply; empty means plain text")


def use_writer(ctx: McpContext, writer: Writer | None = None) -> WriterOut:
    ctx.writer = writer or ctx.writer
    writer = ctx.writer or ctx.settings.mcp_writer
    note = (
        "You write the text now. A tool that needs some stops with a request id."
        if writer == "agent"
        else "Tailrd's own model writes, with the provider, model and key from the settings."
    )
    return WriterOut(
        writer=writer, tailrd_provider=ctx.settings.llm_provider,
        tailrd_writing_model=ctx.settings.write_model,
        tailrd_reading_model=ctx.settings.extract_model, note=note,
    )  # fmt: skip


def writing_task(ctx: McpContext, request_id: str) -> WritingTaskOut:
    req, schema = ctx.desk.request(request_id)
    out = WritingTaskOut(
        request_id=request_id, task=req.task, instructions=req.system, material=req.user,
        reply_schema=json.dumps(schema.model_json_schema()) if schema else "",
    )  # fmt: skip
    return guard_output(out, ctx.profile_or_none())


def submit_text(ctx: McpContext, request_id: str, reply: str) -> TextOut:
    ctx.desk.submit(request_id, reply)
    return TextOut(text="Saved. Call the tool that needed it again with the same arguments.")
