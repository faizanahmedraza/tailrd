"""The connected agent writes the text itself: no API key, same checks, same documents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from mcp import Client
from test_mcp_server import JD_TEXT, all_text, call, data, make_ctx

from privacy_guard import assert_no_personal_data
from tailrd.config import Settings
from tailrd.mcp_server import service
from tailrd.mcp_server.service import McpContext
from tailrd.models.profile import Profile

INVENTED = "I ran a team of 90 engineers at Example Corp and hold a PhD in Physics."
LETTER = [
    "Example Retail is looking for a Data Analyst who can turn store data into decisions. "
    "That is the work I do at BrightMart, where I built weekly sales dashboards in Power BI.",
    "I also automated report preparation there with SQL and Python scripts.",
    "I would be glad to talk through how this fits your team.",
]


def _agent_ctx(tmp: Path, engine: str = "classic") -> tuple[McpContext, Profile]:
    ctx, profile = make_ctx(tmp, engine)
    ctx.writer = "agent"
    return ctx, profile


def _reply(task: dict[str, Any], company: str, role: str) -> dict[str, Any]:
    props = json.loads(task["reply_schema"])["properties"]
    if "must_have" in props:  # reading the posting
        return {"company": company, "role_title": role}
    if "paragraphs" in props:
        if "previous letter had these problems" in task["material"]:
            texts = [f"{company} is hiring a {role}. " + LETTER[0], *LETTER[1:]]
        else:
            texts = [*LETTER, INVENTED]
        return {"paragraphs": [{"text": t} for t in texts]}
    return {}


async def _run(
    c: Client, name: str, args: dict[str, Any], seen: list[dict[str, Any]], profile: Profile,
    company: str = "Example Retail GmbH", role: str = "Data Analyst",
) -> Any:  # fmt: skip
    """What a host agent does: write whatever the tool waits for, then call it again."""
    for _ in range(12):
        result = await c.call_tool(name, args)
        assert_no_personal_data(all_text(result), profile)
        if not result.is_error:
            return data(result)
        message = all_text(result)
        assert "needs text from you" in message, message
        request_id = message.split("request ")[1].split(",")[0]
        shown = await c.call_tool("writing_task", {"request_id": request_id})
        assert_no_personal_data(all_text(shown), profile)
        task = data(shown)
        assert request_id not in [t["request_id"] for t in seen], "asked for the same text twice"
        seen.append(task)
        reply = json.dumps(_reply(task, company, role))
        data(await c.call_tool("submit_text", {"request_id": request_id, "reply": reply}))
    raise AssertionError("the run never finished")


@pytest.mark.usefixtures("no_network")
@pytest.mark.parametrize("engine", ["classic", "graph"])
def test_agent_writes_the_whole_application(tmp_path: Path, engine: str) -> None:
    if engine == "graph":
        pytest.importorskip("langgraph")
    ctx, profile = _agent_ctx(tmp_path, engine)
    seen: list[dict[str, Any]] = []

    async def steps(c: Client) -> tuple[Any, Any, int]:
        job = await _run(c, "analyse_job", {"text": JD_TEXT}, seen, profile)
        answers = [{"key": q["key"], "skip": True} for q in job["questions"]]
        await c.call_tool("answer_gaps", {"draft_id": job["draft_id"], "answers": answers})
        args = {"draft_id": job["draft_id"], "language": "en", "docx": False}
        names = {"company": job["company"], "role": job["role_title"]}
        gen = await _run(c, "generate_application", args, seen, profile, **names)
        before = len(seen)
        # Writing the letter again asks for new text instead of repeating the old one.
        seen.clear()
        again = {"application_id": gen["application_id"], "docx": False}
        letter = await _run(c, "rewrite_cover_letter", again, seen, profile, **names)
        return gen, letter, before

    gen, letter, asked = call(ctx, steps)

    assert asked >= 4  # the posting, the CV, the letter, and the letter's problems
    assert [t["task"] for t in seen] and seen[0]["task"] == "write"
    docs = {d["kind"]: d for d in gen["documents"]}
    assert set(docs) == {"cv", "letter"} and not docs["letter"]["needs_edit"]
    text = letter["text"]["en"]
    assert "Power BI" in text and "90 engineers" not in text and "PhD" not in text
    assert not ctx.desk.requests and not ctx.desk.replies and not ctx.desk.pages


def test_a_reply_in_the_wrong_shape_is_refused_and_can_be_fixed(tmp_path: Path) -> None:
    ctx, _profile = _agent_ctx(tmp_path)

    async def steps(c: Client) -> list[str]:
        waiting = all_text(await c.call_tool("analyse_job", {"text": JD_TEXT}))
        rid = waiting.split("request ")[1].split(",")[0]
        out = []
        for args in (
            {"request_id": rid, "reply": "no json"},
            {"request_id": rid, "reply": '{"must_have": 5}'},
            {"request_id": "unknown", "reply": "{}"},
        ):
            r = await c.call_tool("submit_text", args)
            assert r.is_error
            out.append(all_text(r))
        return out

    no_json, shape, unknown = call(ctx, steps)
    assert "one JSON object" in no_json
    assert "must_have" in shape
    assert "No text is waiting" in unknown
    assert not ctx.desk.replies


def test_the_writer_follows_the_setting_until_the_user_switches(tmp_path: Path) -> None:
    ctx, _profile = make_ctx(tmp_path)
    assert Settings(_env_file=None, TAILRD_MCP_WRITER="agent").mcp_writer == "agent"  # type: ignore[call-arg]

    async def steps(c: Client) -> tuple[bool, bool, bool]:
        own = (await c.call_tool("analyse_job", {"text": JD_TEXT})).is_error
        await c.call_tool("use_writer", {"writer": "agent"})
        agent = (await c.call_tool("analyse_job", {"text": JD_TEXT + "\nMore."})).is_error
        await c.call_tool("use_writer", {"writer": "tailrd"})
        back = (await c.call_tool("analyse_job", {"text": JD_TEXT + "\nMore."})).is_error
        return own, agent, back

    assert call(ctx, steps) == (False, True, False)


def test_use_writer_without_a_choice_names_the_models_and_changes_nothing(tmp_path: Path) -> None:
    ctx, _profile = _agent_ctx(tmp_path)
    ctx.settings = ctx.settings.model_copy(
        update={"llm_write_model": "big-writer", "llm_extract_model": "small-reader"}
    )

    async def steps(c: Client) -> dict[str, Any]:
        return dict(data(await c.call_tool("use_writer", {})))

    out = call(ctx, steps)
    assert (out["tailrd_writing_model"], out["tailrd_reading_model"]) == (
        "big-writer",
        "small-reader",
    )
    assert out["writer"] == ctx.writer == "agent"


def test_a_paused_run_reads_the_link_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, profile = _agent_ctx(tmp_path)
    reads: list[str] = []

    def changing_page(_text: str | None, url: str | None, proxy: str = "") -> tuple[str, str]:
        reads.append(url or "")
        return f"{JD_TEXT}\nVisitors: {len(reads)}", url or ""

    monkeypatch.setattr(service, "get_job_text", changing_page)

    async def steps(c: Client) -> Any:
        return await _run(c, "analyse_job", {"url": "https://jobs.example/1"}, [], profile)

    assert call(ctx, steps)["source_url"] == "https://jobs.example/1"
    assert len(reads) == 1
