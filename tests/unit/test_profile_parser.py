from pathlib import Path

from tailrd.errors import LlmUnavailableError
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.profile import PartialDate, Profile
from tailrd.profile.dateparse import find_range, parse_partial_date
from tailrd.profile.parser import parse_profile
from tailrd.profile.rules import mask_contact, parse_with_rules

FIXTURES = Path(__file__).parent.parent / "fixtures"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def accuracy(checks: list[bool]) -> float:
    return sum(checks) / len(checks)


def en_checks(p: Profile) -> list[bool]:
    e1, e2 = p.experience[0], p.experience[1]
    edu = p.education[0]
    return [
        p.contact.full_name == "Alex Morgan",
        p.contact.email == "alex.morgan@example.com",
        p.contact.phone == "+44 7700 900123",
        p.contact.address.city == "London",
        p.contact.address.country == "United Kingdom",
        [link.label for link in p.contact.links] == ["LinkedIn", "GitHub"],
        len(p.experience) == 2,
        (e1.company, e1.title, e1.location) == ("BrightMart Ltd", "Data Analyst", "London"),
        e1.start == PartialDate(year=2022, month=3) and e1.end is None,
        len(e1.bullets) == 3,
        (e2.company, e2.title) == ("Northfield Logistics", "Junior Analyst"),
        e2.start == PartialDate(year=2020, month=9) and e2.end == PartialDate(year=2022, month=2),
        len(p.education) == 1,
        edu.institution == "University of Leeds",
        edu.degree == "BSc" and edu.field == "Mathematics and Statistics",
        edu.start == PartialDate(year=2016) and edu.end == PartialDate(year=2020),
        edu.grade == "2:1",
        [s.name for s in p.skills]
        == ["Python", "SQL", "pandas", "Power BI", "Excel", "Git", "dbt"],
        [(x.language, x.level) for x in p.languages] == [("English", "native"), ("German", "B1")],
        len(p.certifications) == 1 and p.certifications[0].date == PartialDate(year=2023),
        p.certifications[0].name == "Microsoft PL-300 Power BI Data Analyst",
        len(p.projects) == 1 and p.projects[0].name == "Bike-share demand forecast",
        p.projects[0].technologies == ["Python", "scikit-learn"],
        p.summary is not None and p.summary.startswith("Data analyst with 4 years"),
    ]


def de_checks(p: Profile) -> list[bool]:
    e1, e2 = p.experience[0], p.experience[1]
    edu = p.education[0]
    return [
        p.contact.full_name == "Lena Schneider",
        p.contact.email == "lena.schneider@example.de",
        p.contact.phone == "+49 151 2345678",
        p.contact.address.street == "Lindenstraße 12",
        p.contact.address.postal_code == "80331" and p.contact.address.city == "München",
        len(p.experience) == 2,
        (e1.company, e1.title, e1.location)
        == ("Rheinwerk Logistik GmbH", "Softwareentwicklerin", "München"),
        e1.start == PartialDate(year=2021, month=3) and e1.end is None,
        len(e1.bullets) == 3,
        (e2.company, e2.title) == ("Alpenbyte Software", "Werkstudentin"),
        e2.start == PartialDate(year=2018, month=10) and e2.end == PartialDate(year=2021, month=2),
        edu.institution == "Universität Augsburg",
        edu.degree == "B.Sc." and edu.field == "Informatik",
        edu.grade == "1,9",
        [s.name for s in p.skills]
        == ["Python", "FastAPI", "PostgreSQL", "Docker", "Git", "pytest", "Java"],
        [(x.language, x.level) for x in p.languages] == [("Deutsch", "native"), ("Englisch", "C1")],
        p.certifications[0].name == "AWS Certified Cloud Practitioner",
        p.interests == ["Klettern", "Fotografie"],
        p.summary is not None and p.summary.startswith("Softwareentwicklerin mit 5 Jahren"),
    ]


def test_rules_parse_english_cv() -> None:
    checks = en_checks(parse_with_rules(load("cv_en.txt")))
    assert accuracy(checks) >= 0.9, [i for i, ok in enumerate(checks) if not ok]


def test_rules_parse_german_cv() -> None:
    checks = de_checks(parse_with_rules(load("cv_de.txt")))
    assert accuracy(checks) >= 0.9, [i for i, ok in enumerate(checks) if not ok]


def test_fields_missing_from_text_stay_empty() -> None:
    p = parse_with_rules(load("cv_en.txt"))
    assert p.personal.birth_date is None and p.personal.nationality is None
    assert p.extras.salary_expectation is None and p.contact.address.street is None


def test_date_parsing() -> None:
    assert parse_partial_date("03/2021") == PartialDate(year=2021, month=3)
    assert parse_partial_date("März 2020") == PartialDate(year=2020, month=3)
    assert parse_partial_date("Sept 2019") == PartialDate(year=2019, month=9)
    assert parse_partial_date("2021-03") == PartialDate(year=2021, month=3)
    assert parse_partial_date("Foo 2020") is None
    found = find_range("2016-2020")
    assert found and found[0].start.year == 2016 and found[0].end == PartialDate(year=2020)
    open_ended = find_range("Mar 2022 - heute")
    assert open_ended and open_ended[0].end is None


def test_mask_contact_hides_email_phone_street() -> None:
    masked = mask_contact(load("cv_de.txt"))
    assert "@" not in masked and "2345678" not in masked and "Lindenstraße" not in masked
    assert "München" in masked


LLM_REPLY = """{
  "full_name": "Alex Morgan",
  "summary": "Data analyst with 4 years of experience in retail analytics.",
  "experience": [
    {"company": "BrightMart Ltd", "title": "Data Analyst", "location": "London",
     "start": {"year": 2022, "month": 3}, "current": true,
     "bullets": ["Built weekly sales dashboards in Power BI used by 12 store managers."]},
    {"company": "Globex Corporation", "title": "Senior Analyst",
     "start": {"year": 2019, "month": 1}, "end": {"year": 2020, "month": 8}, "bullets": []}
  ],
  "education": [{"institution": "University of Leeds", "degree": "BSc"}],
  "skills": [{"name": "Python"}, {"name": "Kubernetes"}],
  "languages": [{"language": "English", "level": "native"}]
}"""


def test_llm_parse_drops_ungrounded_items_and_keeps_rule_contact() -> None:
    llm = FakeLlmClient(lambda _r: LLM_REPLY)
    result = parse_profile(load("cv_en.txt"), llm)
    p = result.profile
    assert result.source == "llm"
    assert [e.company for e in p.experience] == ["BrightMart Ltd"]
    assert p.experience[0].end is None
    assert [s.name for s in p.skills] == ["Python"]
    assert any("Globex" in w for w in result.warnings) and any(
        "Kubernetes" in w for w in result.warnings
    )
    assert p.contact.email == "alex.morgan@example.com"


def test_llm_request_contains_no_email_or_phone() -> None:
    llm = FakeLlmClient(lambda _r: "{}")
    parse_profile(load("cv_en.txt"), llm)
    sent = llm.requests[0].user
    assert "alex.morgan@example.com" not in sent and "7700" not in sent
    assert "BrightMart" in sent


def test_llm_failure_falls_back_to_rules() -> None:
    def boom(_req: LlmRequest) -> str:
        raise LlmUnavailableError("The AI provider is down.")

    result = parse_profile(load("cv_en.txt"), FakeLlmClient(boom))
    assert result.source == "rules"
    assert result.profile.experience and "down" in result.warnings[0]


def test_no_llm_uses_rules() -> None:
    assert parse_profile(load("cv_de.txt"), None).source == "rules"


def test_missing_model_dates_are_taken_from_rules() -> None:
    reply = (
        '{"full_name": "Lena Schneider", "experience": ['
        '{"company": "Alpenbyte Software", "title": "Werkstudentin"}]}'
    )
    result = parse_profile(load("cv_de.txt"), FakeLlmClient(lambda _r: reply))
    job = result.profile.experience[0]
    assert job.company == "Alpenbyte Software"
    assert job.start == PartialDate(year=2018, month=10) and job.end == PartialDate(
        year=2021, month=2
    )
    assert not result.warnings
