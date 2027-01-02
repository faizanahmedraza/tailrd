"""Phase 13: the review panel's interface, direct engine, fact check of proposed wording, doctor."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from privacy_guard import LeakRecorder, assert_no_personal_data
from tailrd.config import Settings
from tailrd.doctor import _check_review
from tailrd.errors import ConfigError, LlmUnavailableError, VerificationError
from tailrd.extras import is_installed
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.llm.payload import GuardedLlmClient, build_ledger
from tailrd.models.documents import CvContent, CvItem, CvSection, LetterContent
from tailrd.models.profile import Profile
from tailrd.paths import RAG_EVAL_DIR
from tailrd.review.apply import apply_wording, swap_wording
from tailrd.review.panel import (
    CRITICS,
    MAX_NOTES,
    DirectPanel,
    NoteDraft,
    ReviewInput,
    check_note,
    cv_text,
    engine_name,
    render_markdown,
    run_panel,
    task_text,
)

PROFILE = Profile.model_validate_json((RAG_EVAL_DIR / "profile.json").read_text(encoding="utf-8"))
LEDGER = build_ledger(PROFILE)
JOB = "Platform Engineer at Deichtor Cloud GmbH. Requirements: Kubernetes, AWS, GitLab CI."
CV = CvContent(
    language="en",
    summary="Platform engineer who runs containerised services.",
    sections=[
        CvSection(
            key="experience",
            items=[
                CvItem(
                    title="Platform Engineer",
                    subtitle="Nordwind Logistik GmbH",
                    start="2021-04",
                    open_end=True,
                    bullets=["Ran services with Docker and Kubernetes on AWS."],
                )
            ],
        ),
        CvSection(key="skills", items=[CvItem(text="Kubernetes, Docker, AWS")]),
    ],
)
LETTER = LetterContent(
    language="en", subject="Application: Platform Engineer", salutation="Dear hiring team,",
    paragraphs=["I run containerised services on AWS."], closing="Kind regards",
)  # fmt: skip
INPUT = ReviewInput("en", CV, LETTER, extract_jd(JOB, None).jd)


def settings(tmp: Path, **env: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp / "data"), **env
    )


def notes_reply(*notes: dict[str, str]) -> str:
    return json.dumps({"notes": list(notes)})


GOOD = {"where": "Summary", "issue": "Generic.", "suggestion": "Name the platform.",
        "rewrite": "", "severity": "low"}  # fmt: skip


def test_the_task_holds_the_documents_but_no_personal_data() -> None:
    text = task_text(INPUT)
    assert "<job_posting>" in text and "Kubernetes, Docker, AWS" in text
    assert "I run containerised services on AWS." in text
    assert "Platform Engineer, Nordwind Logistik GmbH (Apr 2021 – Present)" in cv_text(CV)
    assert f"at most {MAX_NOTES} notes" in text
    assert_no_personal_data(text, PROFILE)


def test_direct_engine_asks_each_critic_once_through_the_guard() -> None:
    llm = LeakRecorder(FakeLlmClient(lambda _r: notes_reply(GOOD)), PROFILE)
    found = DirectPanel(GuardedLlmClient(llm, PROFILE)).review(INPUT)
    assert [c.key for c, _ in found] == ["recruiter", "hiring_manager", "ats"]
    assert len(llm.requests) == len(CRITICS)
    assert "recruiter" in llm.requests[0].system.lower()
    assert all(n.notes[0].where == "Summary" for _, n in found)


def test_wording_with_an_invented_fact_is_withheld_with_the_verifiers_reason() -> None:
    critic = CRITICS[1]
    bad = NoteDraft(where="Experience", issue="Vague.", suggestion="Quantify.",
                    rewrite="Cut cloud costs by 973 euros with Terraform.")  # fmt: skip
    note = check_note(critic, bad, LEDGER, INPUT)
    assert note.rewrite == ""
    assert note.withheld.startswith("The proposed wording was not shown:")
    assert "973" in note.withheld and "Terraform" in note.withheld

    fine = bad.model_copy(update={"rewrite": "Ran the services with Docker and Kubernetes on AWS."})
    assert check_note(critic, fine, LEDGER, INPUT).rewrite.startswith("Ran the services")
    assert check_note(critic, fine, LEDGER, INPUT).withheld == ""


BULLET = "Ran services with Docker and Kubernetes on AWS."


@pytest.mark.parametrize(
    ("replaces", "rewrite", "kept"),
    [
        (BULLET, "Ran Docker and Kubernetes services on AWS.", True),
        (f"- {BULLET}", "Ran Docker and Kubernetes services on AWS.", True),
        ("I run containerised services on AWS.", "On AWS, I run containerised services.", True),
        ("Ran services with Docker", "Ran Docker services", False),  # half a sentence
        ("Kubernetes, Docker, AWS", "Kubernetes and Docker on AWS", False),  # the skills list
        ("Something the CV does not say.", "Ran Docker services on AWS.", False),
        (BULLET, "", False),
    ],
)
def test_only_wording_with_a_place_in_the_documents_can_be_applied(
    replaces: str, rewrite: str, kept: bool
) -> None:
    draft = NoteDraft(where="x", issue="x", suggestion="x", rewrite=rewrite, replaces=replaces)
    assert bool(check_note(CRITICS[0], draft, LEDGER, INPUT).replaces) == kept


def test_reviewers_see_the_headings_dates_and_grade_of_the_german_cv() -> None:
    school = CvItem(title="B.Sc. Informatik", start="2015-10", end="2018-09", text="1,9")
    cv = CV.model_copy(
        update={
            "language": "de",
            "sections": [
                *CV.sections,
                CvSection(key="education", items=[school]),
                CvSection(key="languages", items=[CvItem(title="Englisch", text="C1")]),
            ],
        }
    )
    text = cv_text(cv)
    for part in ("PROFIL\n", "BERUFSERFAHRUNG\n", "(04/2021 – heute)", "KENNTNISSE\n", "Note: 1,9",
                 "Englisch: C1"):  # fmt: skip
        assert part in text
    assert "SUMMARY" not in text and "present" not in text


def test_no_button_for_wording_that_takes_the_company_out_of_the_letter() -> None:
    jd = INPUT.jd.model_copy(update={"company": "Deichtor Cloud GmbH"})
    named = "At Deichtor Cloud GmbH, I want to run containerised services on AWS."
    letter = LETTER.model_copy(update={"paragraphs": [named]})
    draft = NoteDraft(where="x", issue="x", suggestion="x", replaces=named,
                      rewrite="I want to run containerised services on AWS.")  # fmt: skip
    note = check_note(CRITICS[0], draft, LEDGER, ReviewInput("en", CV, letter, jd))
    assert note.rewrite and not note.replaces


def test_a_passage_that_stands_twice_is_left_alone() -> None:
    twice = LETTER.model_copy(update={"paragraphs": [BULLET]})
    assert swap_wording(CV, twice, BULLET, "Ran services.") is None


def test_applied_wording_passes_the_fact_check_and_the_humanizer() -> None:
    jd = extract_jd(JOB, None).jd
    cv, letter = apply_wording(CV, LETTER, BULLET, "Ran Docker and Kubernetes on AWS", LEDGER, jd)
    assert cv.sections[0].items[0].bullets == ["Ran Docker and Kubernetes on AWS."]
    assert letter == LETTER
    assert CV.sections[0].items[0].bullets == [BULLET]  # the original is untouched

    for old, new, reason in (
        (BULLET, "Ran services with Terraform and saved 973 euros.", "973"),
        (LETTER.paragraphs[0], "I leverage a proven track record on AWS.", "proven track record"),
        (BULLET, "Ich habe die Dienste mit Docker und Kubernetes auf AWS betrieben.", "language"),
        ("No longer there.", "Ran services.", "no longer in your documents"),
    ):
        with pytest.raises(VerificationError, match=reason):
            apply_wording(CV, LETTER, old, new, LEDGER, jd)


def test_run_panel_collects_checked_notes_per_language(tmp_path: Path) -> None:
    llm = GuardedLlmClient(FakeLlmClient(lambda _r: notes_reply(GOOD, GOOD)), PROFILE)
    steps: list[str] = []
    result = run_panel(
        settings(tmp_path, TAILRD_REVIEW_ENGINE="direct"), llm, LEDGER, [INPUT], steps.append
    )
    assert result.engine == "direct" and not result.warnings
    assert len(result.notes["en"]) == 2 * len(CRITICS)
    assert {n.critic for n in result.notes["en"]} == {"Recruiter", "Hiring manager", "ATS reviewer"}
    assert steps == ["Asking the review panel"]


def test_failures_only_add_a_warning(tmp_path: Path) -> None:
    s = settings(tmp_path, TAILRD_REVIEW_ENGINE="direct")
    assert run_panel(s, None, LEDGER, [INPUT]).warnings == [
        "The review panel needs AI, so it was skipped."
    ]

    def down(_req: LlmRequest) -> str:
        raise LlmUnavailableError("The model is offline.")

    result = run_panel(s, FakeLlmClient(down), LEDGER, [INPUT])
    assert result.notes == {}
    assert result.warnings == ["The review panel gave no answer: The model is offline."]


def test_a_request_with_personal_data_is_never_sent(tmp_path: Path) -> None:
    inner = FakeLlmClient(lambda _r: notes_reply(GOOD))
    jd = INPUT.jd.model_copy(update={"raw_text": f"{JOB}\nContact {PROFILE.contact.email}"})
    leaky = ReviewInput("en", CV, LETTER, jd)
    result = run_panel(
        settings(tmp_path, TAILRD_REVIEW_ENGINE="direct"),
        GuardedLlmClient(inner, PROFILE), LEDGER, [leaky],
    )  # fmt: skip
    assert inner.requests == []
    assert result.notes == {} and "gave no answer" in result.warnings[0]


@pytest.mark.skipif(is_installed("crew"), reason="checks the fallback without CrewAI")
def test_engine_choice_without_crewai(tmp_path: Path) -> None:
    assert engine_name(settings(tmp_path)) == "direct"
    with pytest.raises(ConfigError, match="pip install"):
        engine_name(settings(tmp_path, TAILRD_REVIEW_ENGINE="crew"))
    skipped = run_panel(
        settings(tmp_path, TAILRD_REVIEW_ENGINE="crew"), FakeLlmClient(), LEDGER, [INPUT]
    )
    assert skipped.warnings[0].startswith("The review panel was skipped:")


def test_report_section_says_it_is_not_scored() -> None:
    critic = CRITICS[0]
    notes = [
        check_note(critic, NoteDraft(**{**GOOD, "rewrite": "Platform engineer."}), LEDGER, INPUT),
        check_note(critic, NoteDraft(**{**GOOD, "rewrite": "Led 4711 engineers."}), LEDGER, INPUT),
    ]
    text = render_markdown(notes)
    assert text.startswith("## Second opinions (AI, not scored)")
    assert "Proposed wording (fact-checked): Platform engineer." in text
    assert "the number 4711 is not in your facts" in text
    assert "The reviewers had no notes." in render_markdown([])


def test_doctor_explains_where_crewai_cannot_be_installed(tmp_path: Path) -> None:
    s = settings(tmp_path, TAILRD_REVIEW_ENGINE="direct")
    too_new = _check_review(s, (3, 14))
    assert too_new.ok and "CrewAI cannot be installed on Python 3.14" in too_new.message
    assert "3.10 to 3.13" in too_new.message
    fits = _check_review(s, (3, 12))
    assert '".[crew]"' in fits.message and "off by default" in fits.message
    on = _check_review(settings(tmp_path, TAILRD_REVIEW_PANEL="true"), (3, 12))
    assert on.message.startswith("on by default")
