from datetime import date
from pathlib import Path

from tailrd.gaps.detector import detect_gaps, experience_years
from tailrd.jd.extractor import extract_jd
from tailrd.models.jd import JobDescription, Requirement
from tailrd.models.profile import Experience, LanguageSkill, PartialDate, Profile
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules

ROOT = Path(__file__).parent.parent.parent
TODAY = date(2026, 11, 10)


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def jd_with(*must: Requirement, nice: tuple[Requirement, ...] = ()) -> JobDescription:
    return JobDescription(
        company="Acme",
        role_title="Role",
        job_id="X-1",
        must_have=list(must),
        nice_to_have=list(nice),
    )


def keys(gaps) -> list[str]:  # type: ignore[no-untyped-def]
    return [g.question.key for g in gaps]


def test_english_sample_has_only_a_metric_question() -> None:
    profile = parse_with_rules(read("tests/fixtures/cv_en.txt"))
    jd = extract_jd(read("samples/jd_en.txt"), None).jd
    assert keys(detect_gaps(profile, jd, {}, set(), TODAY)) == ["metric:exp-2"]


def test_german_sample_asks_permit_kubernetes_metric() -> None:
    profile = parse_with_rules(read("tests/fixtures/cv_de.txt"))
    jd = extract_jd(read("samples/jd_de.txt"), None).jd
    gaps = detect_gaps(profile, jd, {}, set(), TODAY)
    assert keys(gaps) == ["permit:work_authorization", "tool:kubernetes", "metric:exp-2"]
    assert [g.required for g in gaps] == [True, False, False]
    assert all(len(g.question.text) < 220 for g in gaps)


def test_answered_and_skipped_questions_are_not_asked_again() -> None:
    profile = parse_with_rules(read("tests/fixtures/cv_de.txt"))
    jd = extract_jd(read("samples/jd_de.txt"), None).jd
    answers = {"permit:work_authorization": "EU citizen"}
    gaps = detect_gaps(profile, jd, answers, {"tool:kubernetes"}, TODAY)
    assert keys(gaps) == ["metric:exp-2"]


def test_answer_text_counts_as_evidence() -> None:
    profile = Profile()
    jd = jd_with(Requirement(text="Experience with Terraform and Docker", kind="tool"))
    first = detect_gaps(profile, jd, {}, set(), TODAY)
    assert keys(first) == ["tool:terraform-docker"]
    # A different key can still be covered by an earlier answer that mentions the tools.
    evidence = {"tool:other": "Used Terraform and Docker at my last job"}
    assert detect_gaps(profile, jd, evidence, set(), TODAY) == []


def test_or_requirement_needs_only_one_skill() -> None:
    profile = set_value(Profile(), "summary", "Built services with Django")
    jd = jd_with(Requirement(text="Experience with FastAPI or Django", kind="tool"))
    assert detect_gaps(profile, jd, {}, set(), TODAY) == []
    both = jd_with(Requirement(text="Experience with FastAPI and Django", kind="tool"))
    assert keys(detect_gaps(profile, both, {}, set(), TODAY)) == ["tool:fastapi"]


def test_years_gap_total_and_overlap_counting() -> None:
    job = Experience(
        id="e1",
        company="A",
        title="Dev",
        start=PartialDate(year=2023, month=1),
        end=PartialDate(year=2024, month=12),
    )
    overlap = Experience(
        id="e2",
        company="B",
        title="Dev",
        start=PartialDate(year=2024, month=1),
        end=PartialDate(year=2024, month=12),
    )
    assert experience_years([job, overlap], TODAY) == 2.0
    profile = Profile(experience=[job])
    jd = jd_with(Requirement(text="At least 5 years of experience", kind="years", min_years=5))
    gap = detect_gaps(profile, jd, {}, set(), TODAY)[0]
    assert (
        gap.reason == "years_unknown"
        and "about 2" in gap.question.text
        and gap.question.kind == "text"
    )
    enough = jd_with(Requirement(text="At least 2 years of experience", kind="years", min_years=2))
    assert detect_gaps(profile, enough, {}, set(), TODAY) == []


def test_skill_years_use_jobs_that_mention_the_skill() -> None:
    py = Experience(
        id="e1",
        company="A",
        title="Python Developer",
        start=PartialDate(year=2024, month=1),
        end=PartialDate(year=2024, month=12),
    )
    profile = Profile(experience=[py])
    jd = jd_with(Requirement(text="3+ years of Python", kind="years", min_years=3))
    gap = detect_gaps(profile, jd, {}, set(), TODAY)[0]
    assert gap.question.key == "years:python" and gap.question.kind == "number"


def test_language_gaps() -> None:
    jd = jd_with(Requirement(text="German at C1", kind="language", level="C1"))
    assert keys(detect_gaps(Profile(), jd, {}, set(), TODAY)) == ["language:german"]
    low = Profile(languages=[LanguageSkill(language="Deutsch", level="B1")])
    gap = detect_gaps(low, jd, {}, set(), TODAY)[0]
    assert gap.reason == "ambiguous" and "B1" in gap.question.text
    ok = Profile(languages=[LanguageSkill(language="German", level="Muttersprache")])
    assert detect_gaps(ok, jd, {}, set(), TODAY) == []
    blank = Profile(languages=[LanguageSkill(language="German", level="")])
    assert detect_gaps(blank, jd, {}, set(), TODAY)[0].reason == "level_unknown"


def test_certificate_and_permit_and_domain() -> None:
    profile = Profile()
    jd = jd_with(
        Requirement(text="A Microsoft PL-300 certification", kind="cert"),
        Requirement(text="Right to work in the UK", kind="permit"),
        Requirement(text="Experience in the insurance industry", kind="domain"),
    )
    assert keys(detect_gaps(profile, jd, {}, set(), TODAY)) == [
        "cert:a-microsoft-pl-300-certification",
        "permit:work_authorization",
        "domain:experience-in-the-insurance-industry",
    ]
    with_permit = set_value(profile, "extras.work_authorization", "UK citizen")
    assert "permit:work_authorization" not in keys(detect_gaps(with_permit, jd, {}, set(), TODAY))


def test_batch_is_capped_and_required_first() -> None:
    must = [Requirement(text=f"Experience with Tool{i}", kind="domain") for i in range(10)]
    nice = tuple(Requirement(text=f"Knowledge of Skill{i}", kind="domain") for i in range(6))
    gaps = detect_gaps(Profile(), jd_with(*must, nice=nice), {}, set(), TODAY)
    assert len(gaps) == 8
    assert [g.required for g in gaps] == [True] * 8
    only_nice = detect_gaps(Profile(), jd_with(nice=nice), {}, set(), TODAY)
    assert len(only_nice) == 3
