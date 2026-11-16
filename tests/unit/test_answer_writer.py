import json
from pathlib import Path

import pytest

from tailrd.errors import ConfigError, ProfileValidationError, VerificationError
from tailrd.generate.answer_writer import fit_to_limit, write_answer
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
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
