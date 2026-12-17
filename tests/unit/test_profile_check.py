from datetime import UTC, date, datetime

from tailrd.llm.payload import build_ledger
from tailrd.models.profile import (
    Bullet,
    Experience,
    Extras,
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
