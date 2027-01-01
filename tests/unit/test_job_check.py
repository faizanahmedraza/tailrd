"""Go or no-go before AI credits are spent on a job."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tailrd.api.main import create_app
from tailrd.cli import app as cli
from tailrd.config import Settings, get_settings
from tailrd.errors import JdFetchError, PageStatusError
from tailrd.gaps.detector import experience_years
from tailrd.jd.check import JobCheck, check_job, german_needed, salary_range, years_needed
from tailrd.jd.fetcher import DownloadedPage
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.application import Application, Status
from tailrd.models.jd import JobDescription, Requirement
from tailrd.models.profile import Extras, LanguageSkill, Profile
from tailrd.profile.choices import WORK_PERMIT
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.search.verify import last_deadline
from tailrd.tracker.repo import TrackerRepo

TODAY = date(2026, 12, 17)
ROOT = Path(__file__).parent.parent.parent
BASE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
TEXT = "Backend Engineer\nNordlicht GmbH\nWe build booking software. You write Python services."


def profile(german: str | None) -> Profile:
    languages = [LanguageSkill(language="German", level=german)] if german else []
    return BASE.model_copy(update={"languages": languages})


def job(
    text: str = TEXT, company: str = "Nordlicht GmbH", url: str | None = None, lang: str = "en"
):  # type: ignore[no-untyped-def]
    return JobDescription(
        company=company, role_title="Backend Engineer", job_id="ref-1", raw_text=text,
        source_url=url, language=lang,  # type: ignore[arg-type]
    )  # fmt: skip


def page(text: str) -> DownloadedPage:
    return DownloadedPage(f"<html><body><p>{text}</p></body></html>", "https://x.example/1", "text/html")  # fmt: skip


def run(tmp_path: Path, jd: JobDescription, german: str | None = "B1", body: str = TEXT) -> JobCheck:  # fmt: skip
    repo = TrackerRepo(tmp_path / "t.db")
    return check_job(jd, profile(german), repo, TODAY, downloader=lambda _u: page(body))


def test_a_clean_job_is_a_go(tmp_path: Path) -> None:
    check = run(tmp_path, job(url="https://x.example/1"))
    assert [x.state for x in check.lines] == ["ok"] * 8
    assert check.go and check.verdict == "Go"


@pytest.mark.parametrize(
    ("status", "company", "state"),
    [
        ("applied", "Nordlicht", "stop"),
        ("rejected", "NORDLICHT GmbH", "stop"),
        ("draft", "Nordlicht", "ok"),
        ("applied", "Nordlicht Reisen", "check"),
    ],
)
def test_earlier_applications(tmp_path: Path, status: Status, company: str, state: str) -> None:
    TrackerRepo(tmp_path / "t.db").add(
        Application(company=company, role="Data Analyst", job_id="", jd_hash="h", status=status)
    )
    assert run(tmp_path, job()).lines[0].state == state


def test_closed_or_unreadable_postings(tmp_path: Path) -> None:
    linked = job(url="https://x.example/1")
    closed = run(tmp_path, linked, body=TEXT + " This job is no longer available.")
    assert closed.lines[1].state == "stop" and closed.verdict == "No-go"
    assert run(tmp_path, linked, body="All our open roles in Hamburg").lines[1].state == "check"
    assert run(tmp_path, job()).lines[1].state == "check"  # pasted text, no link
    repo = TrackerRepo(tmp_path / "t.db")
    for error, state in (
        (PageStatusError("gone", 404), "stop"),
        (PageStatusError("blocked", 403), "check"),
        (JdFetchError("no answer"), "check"),
    ):

        def fail(_url: str, error: Exception = error) -> DownloadedPage:
            raise error

        check = check_job(linked, profile("B1"), repo, TODAY, downloader=fail)
        assert check.lines[1].state == state


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("Fluent German and English", "C1"),
        ("English (C1) and German (B2)", "B2"),
        ("German and English at C1 level", "C1"),
        ("C1 German, English B2", "C1"),
        ("Sehr gute Deutschkenntnisse in Wort und Schrift", "C1"),
        ("Deutsch als Muttersprache", "native"),
        ("German B2/C1", "B2"),
        ("Fluent English, basic German skills", "A2"),
        ("Fluent in English; German is a plus", None),
        ("German C1 is not required", None),
        ("You know the German market and Germany very well", None),
        ("Excellent health plan in our German office", None),
    ],
)
def test_german_level_in_a_posting(text: str, level: str | None) -> None:
    assert german_needed(text) == level


@pytest.mark.parametrize(
    ("needs", "have", "state"),
    [("C1", "B1", "stop"), ("B2", "B1", "check"), ("B1", "B1", "ok"), ("A2", None, "stop")],
)
def test_german_against_the_profile(
    tmp_path: Path, needs: str, have: str | None, state: str
) -> None:
    check = run(tmp_path, job(f"{TEXT}\nGerman {needs}"), german=have)
    assert check.lines[2].state == state


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("5+ years of professional experience", 5),
        ("3-5 years of experience with Python", 3),
        ("Mindestens fünf Jahre Berufserfahrung", 5),
        ("2 years of experience in Go\n8+ years of software experience", 8),
        ("With over 100 years of experience we build pumps", None),
        ("We have 10 years of experience in finance", None),
        ("Ideally 6 years of experience", None),
        ("Up to 3 years of experience", None),
        ("The contract runs for 2 years", None),
        ("6 years of Rust experience", None),  # listed as nice to have below
    ],
)
def test_years_in_a_posting(text: str, years: int | None) -> None:
    extra = [Requirement(text="6 years of Rust experience", kind="years")]
    assert years_needed(job(text).model_copy(update={"nice_to_have": extra})) == years


def test_years_against_the_profile(tmp_path: Path) -> None:
    have = int(experience_years(BASE.experience, TODAY))
    for need, state in ((have, "ok"), (have + 1, "check"), (have + 3, "stop")):
        check = run(tmp_path, job(f"{TEXT}\n{need} years of experience"))
        assert check.lines[4].state == state


def test_years_met_only_with_student_work_are_pointed_out(tmp_path: Path) -> None:
    need = int(experience_years(BASE.experience, TODAY))
    jobs = [j.model_copy(update={"title": "Working Student"}) for j in BASE.experience]
    me = BASE.model_copy(update={"experience": jobs})
    jd = job(f"{TEXT}\n{need} years of experience")
    check = check_job(jd, me, TrackerRepo(tmp_path / "t.db"), TODAY)
    assert check.lines[4].state == "check" and "Without student jobs" in check.lines[4].note


@pytest.mark.parametrize(
    ("title", "text", "state"),
    [
        ("PhD Position in Robotics", TEXT, "check"),
        ("Doktorand (m/w/d) KI", TEXT, "check"),
        ("Research Engineer", "We offer a doctoral position in our lab.", "check"),
        ("ML Engineer", "You have a Master's degree or PhD.", "ok"),
        ("Promotion Manager", TEXT, "ok"),
    ],
)
def test_phd_positions_are_pointed_out(tmp_path: Path, title: str, text: str, state: str) -> None:
    jd = job(text).model_copy(update={"role_title": title})
    assert run(tmp_path, jd).lines[5].state == state


@pytest.mark.parametrize(
    ("text", "pay"),
    [
        ("Salary: €60,000 - €80,000 per year", (60_000, 80_000)),
        ("Gehalt\n60.000 bis 75.500 EUR", (60_000, 75_500)),
        ("Compensation: 60-80k €", (60_000, 80_000)),
        ("Annual salary from EUR 55k", (55_000, 55_000)),
        ("Jahresgehalt ab 52.000,00 €", (52_000, 52_000)),
        ("Salary: $120,000 - $150,000", None),
        ("We raised €60,000 in funding and pay well", None),
        ("Annual learning budget of €10,000", None),
        ("Salary of 4.500 € a month", None),
        ("Annual revenue of €1,060,000 and good pay", None),
        ("Our 60,000 customers pay in EUR", None),
    ],
)
def test_salary_in_a_posting(text: str, pay: tuple[int, int] | None) -> None:
    assert salary_range(text) == pay


def test_pay_below_the_expectation_is_pointed_out_without_the_amount(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    jd = job(f"{TEXT}\nSalary: 40,000 - 45,000 EUR")
    for wish, state in (("€50,000 gross per year", "check"), ("42.000 EUR", "ok"), (None, "ok")):
        person = profile("B1").model_copy(update={"extras": Extras(salary_expectation=wish)})
        line = check_job(jd, person, repo, TODAY).lines[6]
        assert line.state == state and "50,000" not in line.note


@pytest.mark.parametrize(
    ("text", "other", "eu"),
    [
        ("You need an active security clearance.", "check", "check"),
        ("Sicherheitsüberprüfung (Ü2) erforderlich", "check", "check"),
        ("You run Sicherheitsüberprüfungen of our software.", "ok", "ok"),
        ("EU citizenship is a must.", "stop", "ok"),
        ("Only for US citizens", "stop", "check"),
        ("Deutsche Staatsangehörigkeit ist zwingend", "stop", "check"),
        ("EU citizenship or a valid German residence permit", "ok", "ok"),
        ("We hire regardless of German citizenship.", "ok", "ok"),
        ("We are unable to offer visa sponsorship.", "check", "ok"),
        ("Visa sponsorship is not available", "check", "ok"),
        ("We sponsor your visa. No dress code.", "ok", "ok"),
        ("EU citizenship. No sponsorship.", "stop", "ok"),
    ],
)
def test_citizenship_and_permit_rules(tmp_path: Path, text: str, other: str, eu: str) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    permits = (("Residence permit with permission to work", other), (WORK_PERMIT[0], eu))
    for permit, state in permits:
        extras = Extras(eu_work_permit=permit, future_sponsorship="Yes, now")
        person = profile("B1").model_copy(update={"extras": extras})
        line = check_job(job(f"{TEXT}\n{text}"), person, repo, TODAY).lines[7]
        assert line.state == state, line
        assert "Yes, now" not in line.note


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("Application deadline: 2026-11-01", date(2026, 11, 1)),
        ("Bewerbungsfrist: 01.11.2026", date(2026, 11, 1)),
        ("Bewerbungsschluss ist der 1. März 2026", date(2026, 3, 1)),
        ("Please apply by November 1st, 2026", date(2026, 11, 1)),
        ("Closing date\n30 Sept 2026", date(2026, 9, 30)),
        ("Deadline 03/04/2026", date(2026, 4, 3)),
        ("Deadline 2026-11-01. Similar job, deadline 2027-02-01", date(2027, 2, 1)),
        ("Bewerbungsfrist: 31.02.2026", None),
        ("Apply by 1 November", None),
        ("You meet deadlines. Start: 2026-11-01", None),
        ("Founded 2020-01-01, apply now", None),
    ],
)
def test_deadline_in_a_posting(text: str, day: date | None) -> None:
    assert last_deadline(text) == day


def test_a_passed_deadline_is_a_stop(tmp_path: Path) -> None:
    for day, state in (("2026-12-16", "stop"), ("2026-12-17", "check")):  # no link: "check"
        line = run(tmp_path, job(f"{TEXT}\nApplication deadline: {day}")).lines[1]
        assert line.state == state


def test_a_german_posting_without_a_level_is_pointed_out(tmp_path: Path) -> None:
    assert run(tmp_path, job(lang="de")).lines[2].state == "check"


@pytest.mark.parametrize(
    ("company", "extra", "state"),
    [
        ("Hays AG", "", "stop"),
        ("Brightpath Recruiting GmbH", "", "stop"),
        ("Nordlicht GmbH", "Our client is a bank in Hamburg.", "check"),
        ("Nordlicht GmbH", "Im Auftrag unseres Kunden suchen wir dich.", "check"),
        ("Nordlicht GmbH", "You advise our clients. No Personalvermittlung, please.", "ok"),
        ("", "", "check"),
    ],
)
def test_agency_signs(tmp_path: Path, company: str, extra: str, state: str) -> None:
    assert run(tmp_path, job(f"{TEXT} {extra}", company=company)).lines[3].state == state


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Settings with a profile and one sent application to Nordlicht."""
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    settings = get_settings()
    ProfileStore(settings.profile_dir).save(profile("B1"))
    TrackerRepo(settings.data_dir / "tailrd.db").add(
        Application(company="Nordlicht", role="Cook", job_id="", jd_hash="h", status="applied")
    )
    yield settings
    get_settings.cache_clear()


def test_cli_check_prints_the_verdict(home: Settings, tmp_path: Path) -> None:
    file = tmp_path / "job.txt"
    file.write_text(TEXT, encoding="utf-8")
    result = CliRunner().invoke(cli, ["job", "check", str(file), "--company", "Nordlicht GmbH"])
    assert result.exit_code == 0 and "No-go" in result.output
    assert "You already applied to Nordlicht (#1" in result.output


def test_web_stops_before_the_ai_is_used(home: Settings) -> None:
    llm = FakeLlmClient(lambda _r: "{}")
    with TestClient(create_app(home, llm=llm)) as client:
        client.headers["x-tailrd-token"] = client.app.state.token  # type: ignore[attr-defined]
        stopped = client.post("/jobs/analyze", data={"text": TEXT, "use_ai": "1"})
        assert "Quick check: No-go" in stopped.text and llm.requests == []
        client.post("/jobs/analyze", data={"text": TEXT, "use_ai": "1", "checked": "1"})
        assert len(llm.requests) >= 1
        review = client.post("/jobs/analyze", data={"text": TEXT})  # read with simple rules
        assert "Quick check: No-go" in review.text and "job says" in review.text
