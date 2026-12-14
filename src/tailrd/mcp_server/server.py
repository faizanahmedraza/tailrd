"""MCP server over stdio: `tailrd mcp`. Needs the optional extra `tailrd[mcp]`.

Tools are thin wrappers over `service.py`. Documents are written by Tailrd's own configured model
through `GuardedLlmClient`; MCP sampling (borrowing the host's model) is not used. There are no
destructive tools: no profile wipe and no application delete.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, ParamSpec, TypeVar

import anyio.to_thread
from mcp.server.elicitation import AcceptedElicitation, ElicitationResult
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.server.mcpserver.resolve import Elicit, Resolve
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from tailrd import __version__
from tailrd.errors import TailrdError
from tailrd.mcp_server import service
from tailrd.mcp_server.service import (
    AnswerIn,
    AnswersOut,
    ApplicationAnswersOut,
    ApplicationOut,
    CompanyCheckOut,
    GenerationOut,
    JobAnalysis,
    JobSearchOut,
    LanguageChoice,
    LayoutOut,
    McpContext,
    ProfileItem,
    ProfileSummary,
    QuestionIn,
    SavedAnswerOut,
    TextOut,
    WrittenAnswerOut,
)
from tailrd.models.application import Status

P = ParamSpec("P")
R = TypeVar("R")

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
IDEMPOTENT = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)

INSTRUCTIONS = """Tailrd tailors a CV and cover letter (German and/or English) to one job, from the
user's own profile, and never invents experience. Usual flow: analyse_job (text or url) ->
ask the user the returned questions -> answer_gaps -> optionally preview_payload ->
generate_application -> fit_report. Ask the user before saving any answer to their profile.
Contact details, photo and signature are never returned. Documents are saved on the user's computer
under the returned output folder."""


class SaveConsent(BaseModel):
    confirm: bool = False


def _wanted_saves(answers: list[Any]) -> list[AnswerIn]:
    items = [a if isinstance(a, AnswerIn) else AnswerIn.model_validate(a) for a in answers]
    return [a for a in items if a.save_to_profile and not a.skip and a.answer.strip()]


def ask_save_consent(answers: list[Any], ctx: Context) -> SaveConsent | Elicit[SaveConsent]:
    """Ask the user before anything is kept in their profile. A client that cannot ask
    (no elicitation support) gets no consent; the answers are still used for this job."""
    wanted = _wanted_saves(answers)
    caps = ctx.client_capabilities
    if not wanted or caps is None or caps.elicitation is None:
        return SaveConsent(confirm=False)
    listing = "\n".join(f"- {a.key}: {a.answer.strip()}" for a in wanted)
    return Elicit(
        "Keep these answers in your Tailrd profile for future jobs?\n" + listing, SaveConsent
    )


def _tool_errors(fn: Callable[P, R]) -> Callable[P, R]:
    """Turn Tailrd errors into plain messages for the model; details stay in the log."""

    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except TailrdError as exc:
            raise ToolError(exc.user_message) from exc

    return wrapper


def build_server(ctx: McpContext) -> MCPServer:
    server: MCPServer = MCPServer(
        name="tailrd", title="Tailrd", version=__version__, instructions=INSTRUCTIONS
    )

    @server.tool(annotations=READ)
    @_tool_errors
    def profile_summary() -> ProfileSummary:
        """The facts in the active profile that may be used for applications (work history,
        education, skills, confirmed answers). Never includes name or contact details."""
        return service.profile_summary(ctx)

    @server.tool(annotations=READ)
    @_tool_errors
    def list_profiles() -> list[ProfileItem]:
        """The user's profiles and which one is active."""
        return service.list_profiles(ctx)

    @server.tool(annotations=IDEMPOTENT)
    @_tool_errors
    def use_profile(profile_id: str) -> ProfileItem:
        """Switch the active profile (ids from list_profiles)."""
        return service.use_profile(ctx, profile_id)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    @_tool_errors
    def analyse_job(text: str = "", url: str = "", use_ai: bool = True) -> JobAnalysis:
        """Read a job posting (pasted text or a link), save it as a draft and return what it asks
        for plus the questions the profile cannot answer. Reading the same job again continues
        its draft. If `missing` is not empty, call complete_job first."""
        return service.analyse_job(ctx, text, url, use_ai)

    @server.tool(annotations=WRITE)
    @_tool_errors
    def complete_job(draft_id: str, company: str = "", role_title: str = "") -> JobAnalysis:
        """Supply the company or job title when the posting does not name them."""
        return service.complete_job(ctx, draft_id, company, role_title)

    @server.tool(annotations=WRITE)
    async def answer_gaps(
        draft_id: str,
        answers: list[AnswerIn],
        consent: Annotated[ElicitationResult[SaveConsent], Resolve(ask_save_consent)],
    ) -> AnswersOut:
        """Record the user's answers to the questions from analyse_job. Only answer truthfully
        with what the user said; skip a question rather than guess. An answer is kept for
        future jobs only if save_to_profile is set and the user confirms when Tailrd asks."""
        confirmed = isinstance(consent, AcceptedElicitation) and consent.data.confirm
        allowed = {a.key for a in _wanted_saves(answers)} if confirmed else set()
        try:
            return await anyio.to_thread.run_sync(
                functools.partial(service.answer_gaps, ctx, draft_id, answers, allowed)
            )
        except TailrdError as exc:
            raise ToolError(exc.user_message) from exc

    @server.tool(annotations=READ)
    @_tool_errors
    def preview_payload(
        draft_id: str, language: LanguageChoice = "auto", include_letter: bool = True
    ) -> TextOut:
        """Exactly what would be sent to the AI model for this job, before anything is sent."""
        return service.preview_payload(ctx, draft_id, language, include_letter)

    @server.tool(annotations=WRITE)
    @_tool_errors
    def generate_application(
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
        """Write, check and render the CV (and cover letter) as PDF (and Word) files, score the fit
        and track the application. Layout ids come from list_layouts. Takes up to a few minutes.
        review: also ask three AI reviewers for second opinions (`second_opinions`, never scored;
        about 3 extra AI calls per language). Default: the user's setting.
        one_page: a one-page resume instead of a full CV (fails if it cannot fit).
        photo / signature: put the stored photo / signature on the documents (None: the layout's
        default). A posting that asks for no photo always gets none."""
        return service.generate_application(
            ctx, draft_id, language, layout, letter_layout, one_page, docx, include_letter, use_ai,
            review, photo, signature,
        )  # fmt: skip

    @server.tool(annotations=READ)
    @_tool_errors
    def fit_report(application_id: int, language: str = "") -> TextOut:
        """The fit analysis of a generated application: ATS score, recommendation, interview
        chance (an estimate), next steps and interview preparation."""
        return service.fit_report(ctx, application_id, language)

    @server.tool(annotations=READ)
    @_tool_errors
    def open_jobs() -> list[JobAnalysis]:
        """Jobs read earlier but never turned into documents, oldest first: each with its
        draft_id, posting link and open questions. Continue one with complete_job (if `missing`),
        answer_gaps and generate_application, just as after analyse_job."""
        return service.open_jobs(ctx)

    @server.tool(annotations=READ)
    @_tool_errors
    def tracker_list(status: Status | None = None) -> list[ApplicationOut]:
        """The user's applications, optionally filtered by status."""
        return service.tracker_list(ctx, status)

    @server.tool(annotations=READ)
    @_tool_errors
    def tracker_check_companies(companies: list[str]) -> list[CompanyCheckOut]:
        """Whether the user already applied to each company (case and legal form like GmbH
        ignored). Use it to skip employers before suggesting or tailoring jobs. `similar` lists
        near-matches (e.g. a parent or sister company) for you to judge."""
        return service.tracker_check_companies(ctx, companies)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    @_tool_errors
    def search_jobs(
        roles: list[str] | None = None,
        keywords: list[str] | None = None,
        locations: list[str] | None = None,
        preference_name: str = "",
    ) -> JobSearchOut:
        """Search the web for job postings and verify each link. Only works when the user has
        enabled job search with a remote AI model in Tailrd. Without roles or keywords it uses the
        user's saved search preferences. Pass a result's url to analyse_job to apply."""
        return service.search_jobs(ctx, roles, keywords, locations, preference_name)

    @server.tool(annotations=READ)
    @_tool_errors
    def tracker_due() -> list[ApplicationOut]:
        """Applications whose follow-up date has come."""
        return service.tracker_due(ctx)

    @server.tool(annotations=IDEMPOTENT)
    @_tool_errors
    def tracker_set_status(
        application_id: int,
        status: Status,
        note: str | None = None,
        follow_up_on: date | None = None,
    ) -> ApplicationOut:
        """Change an application's status, note or follow-up date."""
        return service.tracker_set_status(ctx, application_id, status, note, follow_up_on)

    @server.tool(annotations=READ)
    @_tool_errors
    def list_layouts() -> list[LayoutOut]:
        """CV and cover letter layouts with the languages they support."""
        return service.list_layouts(ctx)

    @server.tool(annotations=WRITE)
    @_tool_errors
    def write_application_answer(
        question: str = "",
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
        """Write tailored, verified answers to one or more open-ended form questions ("Tell us
        more", "Why us?") in a single AI call from the active profile and saved answers, and store
        them as answers.json and answers.md in the job's folder (never in the database). Pass
        `questions` for multiple questions in one AI call, or `question` for a single one. If
        company/role match tracked applications (in any status) and application_id is omitted,
        returns status 'needs_tracker_choice' with tracker_matches."""
        return service.write_application_answer(
            ctx,
            question,
            questions=questions,
            application_id=application_id,
            company=company,
            role=role,
            limit=limit,
            notes=notes,
            job_text=job_text,
            job_url=job_url,
            create_separate=create_separate,
        )

    @server.tool(annotations=READ)
    @_tool_errors
    def list_application_answers(
        application_id: int | None = None, folder_ref: str = ""
    ) -> ApplicationAnswersOut:
        """List saved open-ended answers in a job folder, or list all job folders that hold
        saved answers."""
        return service.list_application_answers(ctx, application_id, folder_ref)

    @server.tool(annotations=IDEMPOTENT)
    @_tool_errors
    def update_application_answer(
        answer_id: str,
        text: str,
        application_id: int | None = None,
        folder_ref: str = "",
    ) -> SavedAnswerOut:
        """Save the user's edited wording for an open-ended answer in the job's folder."""
        return service.update_application_answer(
            ctx, answer_id, text, application_id=application_id, folder_ref=folder_ref
        )

    @server.resource("tailrd://layouts", mime_type="application/json")
    def layouts_resource() -> str:
        """CV and cover letter layouts."""
        return "[" + ",".join(m.model_dump_json() for m in service.list_layouts(ctx)) + "]"

    @server.resource("tailrd://applications/{application_id}/report", mime_type="text/markdown")
    def report_resource(application_id: str) -> str:
        """Fit report of a generated application."""
        try:
            return service.fit_report(ctx, int(application_id)).text
        except (TailrdError, ValueError) as exc:
            raise ResourceError(getattr(exc, "user_message", "Unknown application.")) from exc

    @server.prompt()
    def tailor_for_job(job: str) -> str:
        """Tailor the CV and cover letter to a job (paste the text or a link)."""
        return (
            "Use Tailrd to tailor my application to this job.\n"
            "1. Call analyse_job with the job below (as url if it is a link, else as text).\n"
            "2. If fields are missing, ask me and call complete_job.\n"
            "3. Ask me each question one by one; I may skip. Call answer_gaps with my answers.\n"
            "4. Call preview_payload and show me what will be sent, then generate_application.\n"
            "5. Summarise the fit report and tell me where the files are.\n\n"
            f"Job:\n{job}"
        )

    return server


def run_stdio(ctx: McpContext) -> None:
    build_server(ctx).run("stdio")
