from datetime import UTC, date, datetime

from tailrd.llm.payload import build_ledger
from tailrd.models.profile import (
    AnswerRecord,
    Bullet,
    Experience,
    Extras,
    LanguageSkill,
    PartialDate,
    Profile,
    Project,
    Skill,
)
from tailrd.profile.check import check_profile
from tailrd.profile.documents import build_portal_fields

TODAY = date(2026, 12, 17)


def job(n: int, start: int, end: int | None, *bullets: str) -> Experience:
    return Experience(
        id=f"exp-{n}", company=f"Firm {n}", title="Engineer",
        start=PartialDate(year=start, month=1),
        end=PartialDate(year=end, month=12) if end else None,
        bullets=[Bullet(text=b) for b in bullets],
    )  # fmt: skip


def test_weak_spots_are_found() -> None:
    profile = Profile(
        summary="Engineer with 3 years of experience in Kafka.",
        experience=[
            job(1, 2018, None, "Led the 2019 migration to Docker"),  # a year is not a result
            job(2, 2024, None, "Cut build time by 40 percent"),
            job(3, 2016, 2017),
        ],
        projects=[Project(id="p-1", name="Shop", technologies=["PostgreSQL"])],
        skills=[Skill(name=n) for n in ("Docker", "AWS (EC2, S3)", "SQL", "Kafka")],
        extras=Extras(permit_expires_on=date(2027, 2, 1), earliest_start="1 March 2026"),
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    found = [(f.kind, f.text) for f in check_profile(profile, TODAY)]
    numbers = [t for k, t in found if k == "number"]
    assert len(numbers) == 2 and "Firm 1" in numbers[0] and "no bullet points" in numbers[1]
    skills = [t for k, t in found if k == "skill"]
    assert len(skills) == 1 and skills[0].startswith("AWS (EC2, S3), Kafka:")
    outdated = " ".join(t for k, t in found if k == "outdated")
    for part in ("2027-02-01", "1 March 2026", "Firm 1 is still marked", "3 years", "2026-01-01"):
        assert part in outdated


def test_a_good_profile_has_no_findings() -> None:
    profile = Profile(
        summary="Engineer with 5 years of experience.",
        experience=[job(1, 2022, None, "Served 20 teams with Docker")],
        skills=[Skill(name="Docker")],
        extras=Extras(permit_expires_on=date(2028, 1, 1), earliest_start="3 months notice"),
        updated_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    assert check_profile(profile, TODAY) == []


def saved(key: str, question: str, answer: str) -> AnswerRecord:
    return AnswerRecord(
        id="x", question_key=key, question=question, answer=answer, status="answered"
    )


def test_answers_that_disagree_with_the_profile_are_found() -> None:
    profile = Profile(
        summary="Engineer with 5 years of experience.",
        experience=[job(1, 2022, None, "Served 20 teams with Docker and Python")],
        skills=[Skill(name="Docker", years=4), Skill(name="Python", years=4)],
        languages=[LanguageSkill(language="German", level="Intermediate / B1")],
        updated_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    ml = "The job asks for Machine Learning. Have you used it?"
    clash = [
        saved("tool:machine-learning", ml, "Yes, 3 years, at Firm 1."),
        saved("years:machine-learning", ml, "4"),
        saved("tool:docker", "The job asks for Docker.", "Yes, 2 years."),
        saved("language:german", "Is your level higher?", "Learning B1/B2"),
        saved("domain:projects", "Complex projects?", "As a Senior Software Engineer I built it."),
    ]
    texts = [f.text for f in check_profile(profile, TODAY, clash) if f.kind == "conflict"]
    assert texts == [
        "German: saved answer ans-4 says B1/B2, your profile says B1.",
        "Machine Learning: saved answer ans-1 says 3 years, saved answer ans-2 says 4 years.",
        "Docker: saved answer ans-3 says 2 years, your skills list says 4 years.",
        'Job title: saved answer ans-5 says "Senior Software Engineer", but no job in your CV has it.',
    ]
    fine = [
        saved("tool:docker", "The job asks for Docker.", "4 years at Firm 1."),
        saved("tool:python", "The job asks for Python.", "3 years at work and 1 years before."),
        saved("language:german", "Is your level higher?", "B1"),
    ]
    assert check_profile(profile, TODAY, fine) == []


def test_portal_only_fields_reach_the_portal_but_never_the_ai() -> None:
    extras = {
        "permit_expires_on": "2027-05-01", "future_sponsorship": "Not now, but later",
        "salary_rule": "Bottom of the range above 50,000 EUR", "consent_talent_pool": "No",
        "consent_marketing": "Ask me each time", "consent_automated_screening": "Yes",
    }  # fmt: skip
    profile = Profile(extras=Extras.model_validate(extras))
    fields = build_portal_fields(profile, profile_id="p", profile_name="P", answers=[], docs=[])
    shown = fields["extras"]
    assert isinstance(shown, dict) and extras.items() <= shown.items()
    assert build_ledger(profile).render() == build_ledger(Profile()).render()
