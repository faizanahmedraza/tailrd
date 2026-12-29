import json
from pathlib import Path

import pytest

from tailrd.errors import ConfigError, ProfileValidationError, VerificationError
from tailrd.generate.answer_writer import (
    OPEN_LIMIT,
    QuestionSpec,
    fit_to_limit,
    parse_limit,
    write_answer,
    write_answers_batch,
)
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.jd import JobDescription
from tailrd.profile.rules import parse_with_rules

ROOT = Path(__file__).parent.parent.parent
PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
JD = extract_jd((ROOT / "samples/jd_en.txt").read_text(encoding="utf-8"), None).jd
Q = "Why do you want to work for us?"
FACT = "At BrightMart I built weekly sales dashboards in Power BI that 12 store managers use every week."
SOURCES = ["exp-1.b1"]


def reply(text: str, sources: list[str] | None = None) -> str:
    return json.dumps({"text": text, "source_ids": SOURCES if sources is None else sources})


def test_an_answer_within_the_limit_is_returned_as_written() -> None:
    llm = FakeLlmClient(lambda _r: reply(FACT))
    r = write_answer(PROFILE, JD, llm, Q, 300)
    assert r.text == FACT and r.length <= 300 and r.warnings == [] and r.lang == "en"
    req = llm.requests[0]
    assert "at most 300 characters" in req.user and Q in req.user
    assert "answer one question" in req.system
    for secret in ("Alex Morgan", "alex.morgan@example.com"):
        assert secret not in req.user


def test_a_too_long_answer_is_sent_back_to_be_shortened() -> None:
    replies = iter([reply(FACT + " " + FACT), reply(FACT)])
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_answer(PROFILE, JD, llm, Q, 120)
    assert r.text == FACT and r.length <= 120 and r.warnings == []
    assert "write at most 120" in llm.requests[1].user


def test_an_answer_that_stays_too_long_is_cut_at_a_sentence_end() -> None:
    long = FACT + " " + FACT.replace("weekly", "daily")
    llm = FakeLlmClient(lambda _r: reply(long))
    r = write_answer(PROFILE, JD, llm, Q, 120)
    assert r.text == FACT and any("shortened" in w for w in r.warnings)


def test_sentences_the_facts_do_not_back_are_left_out() -> None:
    llm = FakeLlmClient(lambda _r: reply(FACT + " I also run 400 deployments every month."))
    r = write_answer(PROFILE, JD, llm, Q, 400)
    assert r.text == FACT and "400" not in r.text
    assert any("left out" in w and "400" in w for w in r.warnings)


def test_a_sentence_the_model_marks_as_unconfirmed_is_shown_to_the_user() -> None:
    guess = "I found the slow step by reading the logs first."
    marked = {"source_ids": SOURCES, "unconfirmed": [guess, "A sentence that is not in the text."]}
    llm = FakeLlmClient(lambda _r: json.dumps({"text": f"{FACT} {guess}", **marked}))
    (warning,) = write_answer(PROFILE, JD, llm, Q, 400).warnings
    assert guess in warning and "Confirm" in warning and "not in the text" not in warning
    items = [{"index": 1, "text": FACT, "source_ids": SOURCES}]
    items.append({"index": 2, "text": f"{FACT} {guess}", **marked})  # type: ignore[dict-item]
    llm = FakeLlmClient(lambda _r: json.dumps({"answers": items}))
    first, second = write_answers_batch(PROFILE, JD, llm, [QuestionSpec(Q), QuestionSpec("Why?")])
    assert first.warnings == [] and guess in second.warnings[0]


def test_nothing_is_returned_when_nothing_can_be_backed() -> None:
    llm = FakeLlmClient(lambda _r: reply("I run 400 deployments every month."))
    with pytest.raises(VerificationError, match="none was written"):
        write_answer(PROFILE, JD, llm, Q, 400)


def test_it_needs_a_model_a_question_and_a_sensible_limit() -> None:
    with pytest.raises(ConfigError, match="AI model"):
        write_answer(PROFILE, JD, None, Q, 300)
    llm = FakeLlmClient(lambda _r: reply(FACT))
    with pytest.raises(ProfileValidationError, match="question"):
        write_answer(PROFILE, JD, llm, "  ", 300)
    for bad in (10, 50_000):
        with pytest.raises(ProfileValidationError, match="limit"):
            write_answer(PROFILE, JD, llm, Q, bad)
    assert llm.requests == []


def test_the_answer_follows_the_language_of_the_question() -> None:
    seen: list[LlmRequest] = []

    def handler(req: LlmRequest) -> str:
        seen.append(req)
        return reply(FACT)

    write_answer(
        PROFILE,
        JD,
        FakeLlmClient(handler),
        "Warum möchten Sie bei uns arbeiten und was reizt Sie an der Stelle?",
        300,
    )
    assert "in German" in seen[0].user


def test_fit_to_limit_keeps_whole_sentences_or_cuts_at_a_word() -> None:
    assert fit_to_limit("One two. Three four. Five six.", 21) == "One two. Three four."
    assert fit_to_limit("short", 50) == "short"
    cut = fit_to_limit("A very long sentence without any stop at all", 20)
    assert len(cut) <= 20 and not cut.endswith(" ") and "stop" not in cut


def test_open_ended_question_allows_no_limit_notes_and_company_role_only() -> None:
    minimal_jd = JobDescription(company="Nordic Labs", role_title="Data Analyst", job_id="ref-1")
    note = "I enjoy building transparent reporting pipelines for retail teams."
    multi = f"{FACT}\n\nI enjoy building transparent reporting pipelines for retail teams."
    llm = FakeLlmClient(lambda _r: reply(multi, ["exp-1.b1", "ans-1"]))
    r = write_answer(
        PROFILE,
        minimal_jd,
        llm,
        "Tell us more about yourself.",
        None,
        notes=note,
    )
    assert r.limit is None
    assert "\n\n" in r.text
    assert r.length <= OPEN_LIMIT
    req = llm.requests[0]
    assert "No character limit is given" in req.user
    assert "No job posting text is available" in req.user
    assert note in req.user


def test_parse_limit_handles_blank_valid_and_invalid_values() -> None:
    assert parse_limit("") is None
    assert parse_limit("  ") is None
    assert parse_limit("500") == 500
    assert parse_limit("1,500") == 1500
    with pytest.raises(ProfileValidationError, match="whole number"):
        parse_limit("abc")
    with pytest.raises(ProfileValidationError, match="between"):
        parse_limit("10")


def test_write_answers_batch_answers_multiple_questions_in_one_llm_call() -> None:
    fact2 = "I also use Power BI to share weekly sales figures with 12 store managers."

    def handler(_req: LlmRequest) -> str:
        return json.dumps(
            {
                "answers": [
                    {"index": 1, "text": FACT, "source_ids": SOURCES},
                    {"index": 2, "text": fact2, "source_ids": SOURCES},
                ]
            }
        )

    llm = FakeLlmClient(handler)
    results = write_answers_batch(
        PROFILE,
        JD,
        llm,
        [
            QuestionSpec("Tell us more about yourself.", None),
            QuestionSpec("Why do you want this role?", 250, "Highlight store manager impact"),
        ],
    )
    assert len(llm.requests) == 1
    assert len(results) == 2
    assert results[0].text == FACT and results[0].limit is None
    assert results[1].text == fact2 and results[1].limit == 250
    assert "Highlight store manager impact" in llm.requests[0].user
