"""Phase 10: the MCP server, driven through the SDK's in-memory client.

Covers the full flow (analyse -> answer -> preview -> generate -> report -> tracker), elicitation
consent, and the privacy rule: no tool result carries the candidate's personal data.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from mcp import Client, types

from privacy_guard import assert_no_personal_data
from tailrd.config import Settings
from tailrd.mcp_server.server import build_server
from tailrd.mcp_server.service import (
    LIST_PAGE,
    McpContext,
    guard_output,
    profile_summary,
    tracker_list,
)
from tailrd.models.application import Application
from tailrd.models.profile import Profile
from tailrd.profile.edit import set_value
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).resolve().parents[2]
TODAY = date(2026, 12, 3)
Elicit = Callable[[Any, types.ElicitRequestParams], Awaitable[types.ElicitResult | types.ErrorData]]


def make_ctx(tmp: Path, engine: str = "auto") -> tuple[McpContext, Profile]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_ENGINE=engine,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"),
        TAILRD_OUTPUT_DIR=str(tmp / "out"),
    )
    profile = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
    profile = set_value(profile, "personal.birth_date", "1991-04-12")
    ProfileStore(settings.profile_dir).save(profile)
    return McpContext(settings, llm=lambda _s: None, today=lambda: TODAY), profile


def call(
    ctx: McpContext, steps: Callable[[Client], Awaitable[Any]], elicit: Elicit | None = None
) -> Any:
    async def run() -> Any:
        async with Client(build_server(ctx), elicitation_callback=elicit) as client:
            return await steps(client)

    return asyncio.run(run())


def data(result: types.CallToolResult) -> Any:
    assert not result.is_error, result.content
    content = result.structured_content
    assert content is not None
    return content.get("result", content) if set(content) == {"result"} else content


def all_text(result: types.CallToolResult) -> str:
    return json.dumps(result.model_dump(mode="json"))


JD_TEXT = (ROOT / "samples/jd_en.txt").read_text(encoding="utf-8")


@pytest.mark.usefixtures("no_network")
@pytest.mark.parametrize("engine", ["classic", "graph"])
def test_full_flow_and_no_personal_data_in_any_result(tmp_path: Path, engine: str) -> None:
    if engine == "graph":
        pytest.importorskip("langgraph")
    ctx, profile = make_ctx(tmp_path, engine)
    results: list[types.CallToolResult] = []

    async def steps(c: Client) -> dict[str, Any]:
        async def tool(name: str, args: dict[str, Any]) -> Any:
            r = await c.call_tool(name, args)
            results.append(r)
            return data(r)

        names = {t.name for t in (await c.list_tools()).tools}
        summary = await tool("profile_summary", {})
        job = await tool("analyse_job", {"text": JD_TEXT, "use_ai": False})
        answers = [{"key": q["key"], "answer": "", "skip": True} for q in job["questions"]]
        recorded = await tool("answer_gaps", {"draft_id": job["draft_id"], "answers": answers})
        preview = await tool("preview_payload", {"draft_id": job["draft_id"], "language": "en"})
        gen = await tool(
            "generate_application",
            {"draft_id": job["draft_id"], "language": "en", "docx": False, "use_ai": False},
        )
        report = await tool("fit_report", {"application_id": gen["application_id"]})
        listed = await tool("tracker_list", {})
        moved = await tool(
            "tracker_set_status",
            {
                "application_id": gen["application_id"],
                "status": "applied",
                "note": "sent",
                "found_on": "JOIN",
                "job_url": "https://jobs.example/1",
                "salary_given": "50000",
                "files_sent": ["Alex_Morgan_CV.pdf"],
            },
        )
        checked = await tool(
            "tracker_check_companies", {"companies": [job["company"], "Unrelated Example AG"]}
        )
        sent = await tool(
            "record_sent_answers",
            {
                "application_id": gen["application_id"],
                "answers": [{"question": "Notice period?", "answer": "4 weeks"}],
            },
        )
        assert sent["answers"][0]["sent_text"] == "4 weeks"
        assert (moved["found_on"], moved["files_sent"]) == ("JOIN", 1)
        no_ai = await c.call_tool("rewrite_cover_letter", {"application_id": gen["application_id"]})
        assert no_ai.is_error and "needs an AI model" in all_text(no_ai)
        layouts = await tool("list_layouts", {})
        res = await c.read_resource(f"tailrd://applications/{gen['application_id']}/report")
        again = await tool("analyse_job", {"text": JD_TEXT, "use_ai": False})
        prompts = [p.name for p in (await c.list_prompts()).prompts]
        return {
            "names": names, "summary": summary, "job": job, "recorded": recorded,
            "preview": preview, "gen": gen, "report": report, "listed": listed, "moved": moved,
            "layouts": layouts, "res": res, "again": again, "prompts": prompts,
            "checked": checked,
        }  # fmt: skip

    out = call(ctx, steps)

    assert {"analyse_job", "answer_gaps", "generate_application", "fit_report"} <= out["names"]
    assert not {"wipe", "delete_profile", "delete_application"} & out["names"]
    assert out["summary"]["facts"]
    assert out["job"]["company"] and out["job"]["role_title"]
    assert set(out["recorded"]["skipped"]) == {q["key"] for q in out["job"]["questions"]}
    assert "Candidate facts" in out["preview"]["text"] or out["preview"]["text"]
    gen = out["gen"]
    assert gen["application_id"] and gen["documents"] == [
        {"kind": "cv", "language": "en", "format": "pdf", "needs_edit": False},
        {"kind": "letter", "language": "en", "format": "pdf", "needs_edit": True},  # no AI used
    ]
    assert (ctx.settings.output_dir / gen["output_folder"]).is_dir()
    assert gen["ats_score"]["en"] >= 0
    assert "ATS score" in out["report"]["text"]
    assert [a["id"] for a in out["listed"]["applications"]] == [gen["application_id"]]
    hit, miss = out["checked"]
    assert hit["already_applied"] and [a["id"] for a in hit["applications"]] == [
        gen["application_id"]
    ]
    assert not miss["already_applied"] and not miss["applications"]
    assert out["moved"]["status"] == "applied" and out["moved"]["notes"] == "sent"
    assert {lay["id"] for lay in out["layouts"]} >= {"ats_safe", "din5008_de"}
    assert "ATS score" in out["res"].contents[0].text
    assert out["again"]["resumed"] and out["again"]["draft_id"] == out["job"]["draft_id"]
    assert out["prompts"] == ["tailor_for_job"]

    for r in results:
        assert_no_personal_data(all_text(r), profile)
    assert profile.contact.full_name not in json.dumps(out, default=str)


def test_application_list_comes_in_pages(tmp_path: Path) -> None:
    ctx, _ = make_ctx(tmp_path, "classic")
    ids = [
        ctx.tracker.add(Application(company=f"C{i}", role="Dev", job_id=str(i), jd_hash=str(i))).id
        for i in range(LIST_PAGE + 3)
    ]
    first, last = tracker_list(ctx), tracker_list(ctx, page=99)  # past the end: the last page
    assert (first.total, first.pages, last.page) == (LIST_PAGE + 3, 2, 2)
    assert [a.id for a in first.applications + last.applications] == ids[::-1]
    assert tracker_list(ctx, "offer").model_dump() == {
        "total": 0, "page": 1, "pages": 1, "applications": [],
    }  # fmt: skip


def _accept(confirm: bool) -> Elicit:
    async def cb(_ctx: Any, _params: types.ElicitRequestParams) -> types.ElicitResult:
        return types.ElicitResult(action="accept", content={"confirm": confirm})

    return cb


@pytest.mark.parametrize(
    ("elicit", "saved"),
    [(None, False), (_accept(False), False), (_accept(True), True)],
    ids=["client-cannot-ask", "user-says-no", "user-confirms"],
)
def test_saving_an_answer_needs_the_users_confirmation(
    tmp_path: Path, elicit: Elicit | None, saved: bool
) -> None:
    ctx, _profile = make_ctx(tmp_path)

    async def steps(c: Client) -> tuple[dict[str, Any], dict[str, Any]]:
        job = data(await c.call_tool("analyse_job", {"text": JD_TEXT, "use_ai": False}))
        key = job["questions"][0]["key"]
        r = await c.call_tool(
            "answer_gaps",
            {"draft_id": job["draft_id"],
             "answers": [{"key": key, "answer": "Yes, two years", "save_to_profile": True}]},
        )  # fmt: skip
        return job, data(r)

    job, out = call(ctx, steps, elicit)
    key = job["questions"][0]["key"]
    assert out["answered"] == [key]
    assert out["saved_to_profile"] == ([key] if saved else [])
    assert out["not_saved"] == ([] if saved else [key])


def test_errors_are_plain_messages(tmp_path: Path) -> None:
    ctx, _ = make_ctx(tmp_path)

    async def steps(c: Client) -> types.CallToolResult:
        return await c.call_tool("generate_application", {"draft_id": "nosuchdraft"})

    r = call(ctx, steps)
    assert r.is_error
    assert "analyse_job" in all_text(r)


def test_personal_values_are_redacted_from_results(tmp_path: Path) -> None:
    ctx, profile = make_ctx(tmp_path)
    email = profile.contact.email
    assert email
    leaky = set_value(profile, "summary", f"Analyst. Write to {email} any time.")
    ProfileStore(ctx.settings.profile_dir).save(leaky)
    out = profile_summary(ctx)
    text = out.model_dump_json()
    assert email not in text and "[kept private]" in text
    assert_no_personal_data(text, leaky)
    assert guard_output(out, None) is out


def test_search_jobs_is_refused_unless_job_search_is_enabled(tmp_path: Path) -> None:
    ctx, _ = make_ctx(tmp_path)

    async def steps(c: Client) -> types.CallToolResult:
        return await c.call_tool("search_jobs", {"roles": ["Data Analyst"]})

    r = call(ctx, steps)
    assert r.is_error and "job search" in all_text(r).lower()


def test_search_jobs_returns_verified_postings_without_personal_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    from tailrd.mcp_server import service
    from tailrd.search.models import SearchPreferences, SearchRun, VerifiedJob

    ctx, profile = make_ctx(tmp_path)
    monkeypatch.setattr(service, "ensure_job_search_ready", lambda _s: None)
    asked: list[SearchPreferences] = []

    def fake_search(prefs: SearchPreferences, _settings: Settings, **_kw: Any) -> SearchRun:
        asked.append(prefs)
        job = VerifiedJob(
            url="https://jobs.example.org/42", company="Hafenblick Analytics GmbH",
            role_title=f"Data Analyst (contact {profile.contact.email})", location="Hamburg",
            posted_date=date(2026, 11, 30), verification="verified", source="web_search",
        )  # fmt: skip
        unchecked = job.model_copy(update={"verification": "unverified"})
        return SearchRun(
            preference_name=prefs.name, ran_at=datetime(2026, 12, 3, tzinfo=UTC),
            results=[job], unverified=[unchecked],
        )  # fmt: skip

    ctx.job_search = fake_search

    async def steps(c: Client) -> types.CallToolResult:
        return await c.call_tool(
            "search_jobs", {"roles": ["Data Analyst"], "locations": ["Hamburg"]}
        )

    out = data(call(ctx, steps))
    assert asked[0].roles == ["Data Analyst"] and asked[0].locations == ["Hamburg"]
    assert out["results"][0]["company"] == "Hafenblick Analytics GmbH"
    assert out["results"][0]["posted"] == "2026-11-30" and out["unverified"] == 1
    assert_no_personal_data(json.dumps(out), profile)

    async def saved(c: Client) -> types.CallToolResult:
        return await c.call_tool("search_jobs", {})

    r = call(ctx, saved)  # no roles and nothing saved
    assert r.is_error and "saved search preferences" in all_text(r)


def test_generate_can_ask_the_review_panel(tmp_path: Path) -> None:
    from tailrd.mcp_server.service import analyse_job, generate_application

    ctx, profile = make_ctx(tmp_path, "classic")
    job = analyse_job(ctx, JD_TEXT, use_ai=False)
    gen = generate_application(
        ctx, job.draft_id, language="en", docx=False, use_ai=True, review=True
    )
    # No AI model is set up in this context, so the panel is skipped with a clear warning.
    assert gen.second_opinions == {}
    assert "The review panel needs AI, so it was skipped." in gen.warnings
    assert_no_personal_data(gen.model_dump_json(), profile)


@pytest.mark.parametrize("engine", ["classic", "graph"])
def test_a_question_left_out_stays_open_and_a_skip_does_not(tmp_path: Path, engine: str) -> None:
    if engine == "graph":
        pytest.importorskip("langgraph")
    from tailrd.mcp_server.service import AnswerIn, analyse_job, answer_gaps, generate_application

    ctx, _profile = make_ctx(tmp_path, engine)
    text = JD_TEXT.replace("Must have:\n", "Must have:\n- Terraform\n- Kubernetes\n")
    first = analyse_job(ctx, text, use_ai=False)
    skipped, later = "tool:terraform", "tool:kubernetes"
    assert {skipped, later} <= {q.key for q in first.questions}
    answer_gaps(ctx, first.draft_id, [AnswerIn(key=skipped, skip=True)], set())
    generate_application(ctx, first.draft_id, language="en", docx=False, use_ai=False)
    other = analyse_job(
        ctx, text.replace("Northwind", "Nordlicht").replace("0417", "0418"), use_ai=False
    )
    assert other.draft_id != first.draft_id
    keys = {q.key for q in other.questions}
    assert later in keys and skipped not in keys


def test_open_jobs_lists_read_jobs_until_documents_exist(tmp_path: Path) -> None:
    from tailrd.mcp_server.service import analyse_job, generate_application, open_jobs

    ctx, profile = make_ctx(tmp_path, "classic")
    job = analyse_job(ctx, JD_TEXT, use_ai=False)
    listed = open_jobs(ctx)
    assert [j.draft_id for j in listed] == [job.draft_id]
    assert listed[0].questions == job.questions
    assert_no_personal_data(json.dumps([j.model_dump(mode="json") for j in listed]), profile)
    generate_application(ctx, job.draft_id, language="en", docx=False, use_ai=False)
    assert open_jobs(ctx) == []


class _StopError(Exception):
    """Stops generate_application right after its options are built."""


def test_summary_flags_stored_photo_and_signature_without_sharing_them(tmp_path: Path) -> None:
    ctx, profile = make_ctx(tmp_path)
    before = profile_summary(ctx)
    assert (before.has_photo, before.has_signature) == (False, False)
    store = ProfileStore(ctx.settings.profile_dir)
    store.assets_dir.mkdir(parents=True)
    (store.assets_dir / "photo.jpg").write_bytes(b"x")
    (store.assets_dir / "signature.png").write_bytes(b"x")
    profile = set_value(profile, "personal.photo_file", "photo.jpg")
    store.save(set_value(profile, "personal.signature_file", "signature.png"))
    after = profile_summary(ctx)
    assert (after.has_photo, after.has_signature) == (True, True)
    assert "photo.jpg" not in after.model_dump_json()


@pytest.mark.parametrize("no_photo_job", [False, True])
def test_generate_passes_photo_signature_and_one_page_choices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_photo_job: bool
) -> None:
    from tailrd.mcp_server import service

    ctx, _profile = make_ctx(tmp_path, "classic")
    job = service.analyse_job(ctx, JD_TEXT, use_ai=False)
    assert job.no_photo_requested is False
    if no_photo_job:
        record = ctx.drafts.load(job.draft_id)
        assert record is not None and record.jd is not None
        record.jd = record.jd.model_copy(update={"no_photo_requested": True})
        ctx.drafts.save(record)
    seen: dict[str, Any] = {}

    def capture(*_args: Any, **kwargs: Any) -> None:
        seen.update(kwargs)
        raise _StopError

    monkeypatch.setattr(service, "make_options", capture)
    with pytest.raises(_StopError):
        service.generate_application(
            ctx, job.draft_id, one_page=True, use_ai=False, photo=True, signature=False
        )
    assert seen["photo"] is (not no_photo_job)  # the employer's "no photo" wins
    assert seen["signature"] is False
    assert seen["cv_one_page"] is True


def test_tailrd_mcp_runs_over_stdio(tmp_path: Path) -> None:
    """The real `tailrd mcp` process: stdout carries only protocol messages."""
    import os
    import sys

    from mcp import StdioServerParameters

    exe = Path(sys.executable).with_name("tailrd")
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("TAILRD_", "PYTHONPATH"))},
        "TAILRD_LLM_PROVIDER": "fake",
        "TAILRD_DATA_DIR": str(tmp_path / "data"),
        "TAILRD_OUTPUT_DIR": str(tmp_path / "out"),
    }
    params = StdioServerParameters(command=str(exe), args=["mcp"], env=env, cwd=str(tmp_path))

    async def run() -> tuple[set[str], types.CallToolResult]:
        async with Client(params) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            return names, await client.call_tool("list_layouts", {})

    names, layouts = asyncio.run(run())
    assert "generate_application" in names
    assert data(layouts)


def test_use_profile_needs_the_users_choice_of_switch(tmp_path: Path) -> None:
    ctx, _profile = make_ctx(tmp_path)
    registry = ProfileRegistry(ctx.settings.data_dir)
    registry.create("Second")

    async def steps(c: Client) -> bool:
        unasked = await c.call_tool("use_profile", {"profile_id": "second"})
        await c.call_tool("use_profile", {"profile_id": "second", "switch": "complete"})
        return bool(unasked.is_error)

    assert call(ctx, steps)
    assert registry.active_id == "second" and registry.separate
