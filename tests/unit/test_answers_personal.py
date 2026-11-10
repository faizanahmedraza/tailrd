from datetime import date
from pathlib import Path

import pytest

from tailrd.errors import ProfileValidationError
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.profile.answers import AnswersLog, merge_into_profile
from tailrd.profile.edit import set_value
from tailrd.profile.views import personal_for_cv


def test_answer_is_reused_by_key(tmp_path: Path) -> None:
    log = AnswersLog(tmp_path / "answers.json")
    assert log.answered() == {}
    log.record("permit:eu", "Do you have a work permit for the EU?", "Yes, EU citizen")
    log.record("permit:eu", "Do you have a work permit for the EU?", "Yes, Blue Card")
    assert log.answered() == {"permit:eu": "Yes, Blue Card"}
    latest = log.latest("permit:eu")
    assert latest is not None and latest.answer == "Yes, Blue Card"
    assert log.latest("nope") is None


def test_skip_is_remembered_as_known_gap(tmp_path: Path) -> None:
    log = AnswersLog(tmp_path / "answers.json")
    log.record("tool:kubernetes", "Experience with Kubernetes?", None, status="skipped")
    assert log.known_gaps() == {"tool:kubernetes"}
    assert "tool:kubernetes" not in log.answered()
    log.record("tool:kubernetes", "Experience with Kubernetes?", "Used it for 1 year at X")
    assert log.known_gaps() == set()


def test_answer_needs_text(tmp_path: Path) -> None:
    with pytest.raises(ProfileValidationError):
        AnswersLog(tmp_path / "a.json").record("k", "q", "  ")


def test_file_is_readable_utf8(tmp_path: Path) -> None:
    log = AnswersLog(tmp_path / "answers.json")
    log.record("language:de", "Deutschniveau?", "Verhandlungssicher, Größe")
    assert "Größe" in (tmp_path / "answers.json").read_text(encoding="utf-8")


def test_merge_only_with_consent() -> None:
    p = Profile()
    no = AnswerRecord(
        id="a",
        question_key="k",
        question="q",
        answer="3 months",
        status="answered",
        save_to_profile=False,
        applies_to="extras.notice_period",
    )
    yes = no.model_copy(update={"save_to_profile": True})
    assert merge_into_profile(p, no).extras.notice_period is None
    assert merge_into_profile(p, yes).extras.notice_period == "3 months"
    skill = yes.model_copy(update={"applies_to": "skills", "answer": "Kubernetes"})
    assert merge_into_profile(p, skill).skills[0].name == "Kubernetes"


def test_personal_fields_excluded_unless_opted_in() -> None:
    p = set_value(Profile(), "personal.birth_date", "1990-01-31")
    p = set_value(p, "personal.nationality", "German")
    p = set_value(p, "personal.marital_status", "single")
    assert personal_for_cv(p, set()) == {}
    assert personal_for_cv(p, {"nationality"}) == {"nationality": "German"}
    assert personal_for_cv(p, {"birth_date", "birth_place"}) == {
        "birth_date": date(1990, 1, 31).isoformat()
    }
