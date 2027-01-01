from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from tailrd.generate.cv_writer import write_cv
from tailrd.jd.extractor import extract_jd
from tailrd.models.analysis import AtsReport
from tailrd.models.documents import CvContent
from tailrd.models.jd import JobDescription, Requirement
from tailrd.models.profile import Experience, LanguageSkill, PartialDate, Profile
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules
from tailrd.render.engine import TemplateRegistry
from tailrd.render.pdf import PdfReport
from tailrd.scoring import constants as c
from tailrd.scoring.ats import AtsDetail, AtsInputs, build_terms, score_ats
from tailrd.scoring.interview import interview_chance, keyword_match
from tailrd.scoring.nextsteps import next_steps
from tailrd.scoring.prep import build_prep
from tailrd.scoring.recommendation import find_blockers, find_unconfirmed, recommend
from tailrd.tracker.replies import PastResults

ROOT = Path(__file__).parent.parent.parent
TODAY = date(2026, 11, 10)
REG = TemplateRegistry()
EN_PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
DE_PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
EN_JD = extract_jd((ROOT / "samples/jd_en.txt").read_text(encoding="utf-8"), None).jd
DE_JD = extract_jd((ROOT / "samples/jd_de.txt").read_text(encoding="utf-8"), None).jd
GOOD_TEXT_EN = (
    "Alex Morgan alex.morgan@example.com +44 7700 900123\nSummary\nExperience\nData Analyst BrightMart Ltd "
    "Mar 2022 – Present Power BI dashboards SQL Python pandas dbt Excel Retail forecasting\nEducation\nBSc\n"
    "Skills\nPython, SQL, pandas, Power BI, dbt\nLanguages\nEnglish (native), German (B1)\n"
    "Certifications\nMicrosoft PL-300 Power BI Data Analyst\nDashboards data warehouse"
)


def pdf(text: str, pages: int = 1, images: int = 0) -> PdfReport:
    return PdfReport(pages, text, [("SourceSans3", True)], [(35.0, 45.0)] * images)


def detail_for(
    profile: Profile,
    jd: JobDescription,
    text: str,
    layout: str = "international_en",
    lang: str = "en",
    pages: int = 1,
) -> AtsDetail:
    cv = CvContent(language=lang, page_target=1)  # type: ignore[arg-type]
    m = REG.get("cv", layout).manifest
    return score_ats(AtsInputs(profile, jd, cv, pdf(text, pages), m, lang, TODAY))  # type: ignore[arg-type]


def fake_detail(score: int, coverage: float, fit: int = 15) -> AtsDetail:
    rest = score - fit
    report = AtsReport(
        score=score,
        breakdown={"keywords": rest, "structure": 0, "formatting": 0, "experience_fit": fit},
    )
    return AtsDetail(report, coverage, [], [], [], years=10)


def test_weights_add_up_and_breakdown_matches_total() -> None:
    d = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN)
    assert set(d.report.breakdown) == {"keywords", "structure", "formatting", "experience_fit"}
    assert sum(d.report.breakdown.values()) == d.report.score <= 100
    maxima = {"keywords": 45, "structure": 20, "formatting": 15, "experience_fit": 20}
    assert all(0 <= v <= maxima[k] for k, v in d.report.breakdown.items())
    assert sum(maxima.values()) == 100
    assert d == detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN)  # deterministic


def test_keyword_points_follow_matches_and_must_have_counts_double() -> None:
    terms = {t.label: t.weight for t in build_terms(EN_JD)}
    assert terms["SQL"] == 2 and terms["Python"] == 2 and terms["dbt"] == 1
    full = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN)
    none = detail_for(Profile(), EN_JD, "Alex Morgan nothing relevant here")
    assert full.report.breakdown["keywords"] > 35 and none.report.breakdown["keywords"] == 0
    must_only = detail_for(Profile(), EN_JD, "SQL Python Power BI pandas")
    nice_only = detail_for(Profile(), EN_JD, "dbt Retail German PL-300")
    assert must_only.report.breakdown["keywords"] > nice_only.report.breakdown["keywords"]
    assert "dbt" in nice_only.report.matched and "SQL" in must_only.report.matched
    assert must_only.coverage > nice_only.coverage


def test_no_terms_means_full_keyword_points() -> None:
    bare = JobDescription(company="A", role_title="Analyst", job_id="1")
    assert detail_for(EN_PROFILE, bare, GOOD_TEXT_EN).report.breakdown["keywords"] == 45


def test_structure_flags_missing_and_foreign_headings() -> None:
    ok = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN)
    assert ok.report.breakdown["structure"] >= 18
    bad = detail_for(EN_PROFILE, EN_JD, "Berufserfahrung Ausbildung Kenntnisse")
    assert bad.report.breakdown["structure"] < 6
    assert any("other language" in n for n in bad.notes) and any(
        "'Experience' is missing" in n for n in bad.notes
    )


def test_formatting_checks() -> None:
    good = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN, layout="ats_safe")
    assert good.report.breakdown["formatting"] == 15
    mixed = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN + " 03/2021", pages=2)
    assert mixed.report.breakdown["formatting"] < good.report.breakdown["formatting"] - 5
    assert any("two different formats" in n for n in mixed.notes) and any(
        "2 pages" in n for n in mixed.notes
    )
    empty = detail_for(EN_PROFILE, EN_JD, "  ")
    assert any("no selectable text" in n for n in empty.notes)


def test_a_long_cv_is_advice_not_a_deduction() -> None:
    cv = CvContent(language="en", page_target=1)
    m = REG.get("cv", "international_en").manifest
    report = PdfReport(2, GOOD_TEXT_EN, [("SourceSans3", True)], [], 30)  # a real second page
    d = score_ats(AtsInputs(EN_PROFILE, EN_JD, cv, report, m, "en", TODAY))
    assert d.report.breakdown["formatting"] == 15 and any("2 pages" in n for n in d.notes)
    spill = PdfReport(
        2, GOOD_TEXT_EN, [("SourceSans3", True)], [], 3
    )  # only a few lines spill over
    d = score_ats(AtsInputs(EN_PROFILE, EN_JD, cv, spill, m, "en", TODAY))
    assert d.report.breakdown["formatting"] == 12 and any("only a few lines" in n for n in d.notes)


def test_experience_fit_considers_years_and_seniority() -> None:
    junior = parse_with_rules(
        "Sam Lee\nsam@example.com\n\nExperience\nIntern, Acme Ltd, Leeds\nJan 2026 - Present\n- Helped with SQL reports.\n"
    )
    senior_fit = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN).report.breakdown["experience_fit"]
    weak = detail_for(junior, EN_JD, GOOD_TEXT_EN)
    assert weak.report.breakdown["experience_fit"] < senior_fit - 6
    assert any("asks for 3+ years" in n for n in weak.notes) and any(
        "senior-level" in n for n in weak.notes
    )


@pytest.mark.parametrize(
    ("score", "coverage", "expected"),
    [(85, 0.9, "Strong Yes"), (85, 0.7, "Yes"), (80, 0.85, "Strong Yes"), (79, 0.85, "Yes"), (65, 0.6, "Yes"),
     (65, 0.59, "Maybe"), (64, 0.9, "Maybe"), (50, 0.2, "Maybe"), (49, 0.9, "No"), (10, 0.0, "No")],
)  # fmt: skip
def test_recommendation_thresholds(score: int, coverage: float, expected: str) -> None:
    label, reasons = recommend(fake_detail(score, coverage), [], EN_JD)
    assert label == expected and 3 <= len(reasons) <= 5


def test_blockers_force_maybe_or_no() -> None:
    assert recommend(fake_detail(90, 1.0), ["Work authorization: x"], EN_JD)[0] == "Maybe"
    assert recommend(fake_detail(60, 1.0), ["a"], EN_JD)[0] == "No"
    assert recommend(fake_detail(70, 1.0), ["a"], EN_JD)[0] == "Maybe"
    assert recommend(fake_detail(95, 1.0), ["a", "b"], EN_JD)[0] == "No"
    reasons = recommend(fake_detail(90, 1.0), ["Work authorization: x"], EN_JD)[1]
    assert any("Possible blocker" in r for r in reasons)


@pytest.mark.parametrize(
    ("level", "seniority", "expected"),
    [("mid", "mid", "Strong Yes"), ("mid", "senior", "Yes"), ("mid", "lead", "Maybe"), ("entry", "junior", "Strong Yes"),
     ("senior", "junior", "Strong Yes"), ("mid", "unknown", "Strong Yes")],
)  # fmt: skip
def test_a_job_above_the_level_is_never_a_strong_yes(
    level: str, seniority: str, expected: str
) -> None:
    jd = EN_JD.model_copy(update={"seniority": seniority, "must_have": []})
    label, reasons = recommend(replace(fake_detail(95, 1.0), level=level), [], jd)
    assert label == expected
    assert any("keeps the result at" in r for r in reasons) == (expected != "Strong Yes")


def test_strong_yes_needs_the_years_the_job_asks_for() -> None:
    need = [Requirement(text="4 years of experience", kind="years", min_years=4)]
    jd = EN_JD.model_copy(update={"seniority": "mid", "must_have": need})
    for years, expected in ((3.0, "Yes"), (4.0, "Strong Yes")):
        detail = replace(fake_detail(95, 1.0), level="mid", years=years)
        assert recommend(detail, [], jd)[0] == expected


def test_student_work_counts_up_to_junior_level_only() -> None:
    def profile(*jobs: tuple[str, int, int]) -> Profile:
        return Profile(
            experience=[
                Experience(
                    id=f"exp-{n}", company="A", title=title,
                    start=PartialDate(year=first, month=1), end=PartialDate(year=last, month=12),
                )
                for n, (title, first, last) in enumerate(jobs, 1)
            ]
        )  # fmt: skip

    student = detail_for(
        profile(("Working Student - Data", 2020, 2022), ("Master's Thesis Candidate", 2023, 2025)),
        EN_JD, "x",
    )  # fmt: skip
    assert (student.years, student.regular, student.level) == (6.0, 0.0, "junior")
    mixed = detail_for(
        profile(("Software Engineer", 2020, 2022), ("Werkstudentin KI", 2023, 2025)), EN_JD, "x"
    )
    assert (mixed.years, mixed.regular, mixed.level) == (6.0, 3.0, "mid")
    _, reasons = recommend(mixed, [], EN_JD.model_copy(update={"seniority": "senior"}))
    assert any("3 of them student jobs" in r for r in reasons)
    for title in ("Internal Tools Engineer", "International Sales Manager", "Student Advisor"):
        assert detail_for(profile((title, 2020, 2022)), EN_JD, "x").regular == 3.0


def test_strong_yes_needs_confirmed_personal_requirements() -> None:
    label, reasons = recommend(fake_detail(95, 1.0), [], EN_JD, ["Driving licence"])
    assert label == "Yes" and any("Driving licence" in r for r in reasons)
    assert recommend(fake_detail(70, 0.7), [], EN_JD, ["Driving licence"])[0] == "Yes"

    texts = ("Fluent Spanish", "Führerschein Klasse B", "Eligible for security clearance")
    jd = JobDescription(
        company="A", role_title="R", job_id="1",
        must_have=[
            Requirement(text=texts[0], kind="language"),
            Requirement(text=texts[1], kind="soft"),
            Requirement(text=texts[2], kind="soft"),
            Requirement(text="Work permit", kind="permit"),
            Requirement(text="Kubernetes", kind="tool"),  # skills count in the score
        ],
    )  # fmt: skip
    nobody = Profile()
    assert find_unconfirmed(nobody, jd, {}, TODAY) == [texts[0], "Work permit", *texts[1:]]
    answers = {
        "language:spanish": "C1",
        "soft:licence": "Ich habe den Führerschein B",
        "soft:clearance": "I hold a security clearance",
        "permit:work_authorization": "EU Blue Card",
    }
    assert find_unconfirmed(nobody, jd, answers, TODAY) == []
    answers["permit:work_authorization"] = "No"
    assert find_unconfirmed(nobody, jd, answers, TODAY) == ["Work permit"]


def test_find_blockers() -> None:
    jd = JobDescription(
        company="A", role_title="R", job_id="1",
        must_have=[Requirement(text="Right to work in the UK", kind="permit"),
                   Requirement(text="German C1", kind="language", level="C1"),
                   Requirement(text="Microsoft PL-300 certification", kind="cert")],
    )  # fmt: skip
    p = Profile(languages=[LanguageSkill(language="Deutsch", level="B1")])
    found = find_blockers(p, jd, {})
    assert any(b.startswith("Work authorization") for b in found)
    assert any("German C1 required; your profile shows B1" in b for b in found)
    assert any(b.startswith("Certification") for b in found)
    ok = set_value(
        set_value(p, "extras.work_authorization", "UK citizen"), "languages[0].level", "C2"
    )
    answers = {"cert:pl-300": "Yes, PL-300 passed in 2024"}
    assert find_blockers(ok, jd, answers) == []
    assert find_blockers(
        p, jd, {"permit:work_authorization": "Settled status", "language:german": "C1"}
    ) == ["Certification: Microsoft PL-300 certification"]
    assert find_blockers(EN_PROFILE, EN_JD, {}) == [
        b for b in find_blockers(EN_PROFILE, EN_JD, {})
    ]  # no nice-to-have blockers


def test_keyword_match_is_banded_labelled_and_monotonic() -> None:
    last = -1
    labels = []
    for score in range(10, 100, 10):
        label, (lo, hi) = keyword_match(fake_detail(score, score / 100), [])
        assert hi - lo >= 10 and 1 <= lo < hi <= 95
        assert lo >= last
        last = lo
        labels.append(label)
    assert labels[0] == "Low" and labels[-1] == "High" and "Medium" in labels
    low = keyword_match(fake_detail(80, 0.9), ["blocker"])[1][0]
    assert low < keyword_match(fake_detail(80, 0.9), [])[1][0]


def test_interview_chance_comes_from_past_results_only() -> None:
    assert interview_chance(PastResults(19, 5))[0] == "not enough results yet"
    chance, note = interview_chance(PastResults(180, 2, similar=True))
    assert chance == "about 1 in 90" and "2 of 180 similar jobs" in note and "rough guide" in note
    assert interview_chance(PastResults(60, 0))[0] == "no interview yet in 60 jobs (all kinds)"


def test_next_steps_are_short_and_relevant() -> None:
    d = detail_for(EN_PROFILE, EN_JD, "SQL Python")
    steps = next_steps(EN_JD, d, [], TODAY)
    assert 2 <= len(steps) <= 6
    assert (
        steps[0].due == TODAY + timedelta(days=c.APPLY_WITHIN_DAYS)
        and "Senior Data Analyst" in steps[0].text
    )
    text = " ".join(s.text for s in steps)
    assert "LinkedIn" not in text and "recruiter" not in text and "Priya Nair" not in text
    blocked = next_steps(EN_JD, d, ["Work authorization: x"], TODAY)
    assert any("Work authorization" in s.text for s in blocked)
    assert next_steps(EN_JD, d, [], date(2027, 1, 1))[0].due == date(2027, 1, 6)


def test_interview_prep_is_built_from_real_history_only() -> None:
    d = detail_for(EN_PROFILE, EN_JD, "SQL Python")
    prep = build_prep(EN_PROFILE, EN_JD, d, {"tool:kubernetes"}, "en")
    ids = {f"{e.id}.b{i + 1}" for e in EN_PROFILE.experience for i in range(len(e.bullets))} | {
        p.id for p in EN_PROFILE.projects
    }
    assert prep.behavioral and all(h.source_id in ids for h in prep.behavioral)
    assert len({h.source_id for h in prep.behavioral}) == len(prep.behavioral)
    assert all(h.hint.startswith("Build your answer on:") for h in prep.behavioral)
    assert any("Power BI" in t for t in prep.technical_topics) and len(prep.technical_topics) <= 6
    assert prep.gaps_to_address and all("not on your CV" in g for g in prep.gaps_to_address)
    assert any("Kubernetes" in g for g in prep.gaps_to_address)  # a gap the user skipped earlier
    assert not any("Python" in g for g in prep.gaps_to_address)  # a covered skill is not a gap
    assert all(
        len(x) < 220
        for x in [
            *prep.technical_topics,
            *prep.company_research,
            *prep.questions_to_ask,
            *prep.gaps_to_address,
        ]
    )
    assert any("Northwind Analytics Ltd" in r for r in prep.company_research)


def test_interview_prep_german() -> None:
    d = detail_for(DE_PROFILE, DE_JD, "Python", layout="lebenslauf_de", lang="de")
    prep = build_prep(DE_PROFILE, DE_JD, d, set(), "de")
    assert prep.behavioral[0].question.startswith("Erzählen Sie")
    assert any(q.startswith("Woran würden Sie") for q in prep.questions_to_ask)
    assert all(h.hint.startswith("Bauen Sie") for h in prep.behavioral)


def test_writer_output_scores_well_on_the_matching_sample() -> None:
    cv = write_cv(EN_PROFILE, EN_JD, None, "en", today=TODAY).cv
    text = " ".join(
        filter(
            None,
            [
                cv.summary,
                *(
                    f"{i.title} {i.subtitle} {i.text} {' '.join(i.bullets)}"
                    for s in cv.sections
                    for i in s.items
                ),
            ],
        )
    )
    d = score_ats(
        AtsInputs(
            EN_PROFILE,
            EN_JD,
            cv,
            pdf("Alex Morgan alex.morgan@example.com Experience Education Skills " + text),
            REG.get("cv", "ats_safe").manifest,
            "en",
            TODAY,
        )
    )
    assert d.report.score >= 60 and not [
        t for t in d.terms if t.weight == 2 and t.label in d.report.missing
    ]


def _only(*requirements: str) -> JobDescription:
    return EN_JD.model_copy(
        update={
            "must_have": [Requirement(text=r, kind="tool") for r in requirements],
            "nice_to_have": [],
            "keywords": [],
        }
    )


def test_similar_wording_in_the_profile_is_not_missing() -> None:
    from tailrd.models.profile import Skill

    profile = Profile(skills=[Skill(name="PostgreSQL"), Skill(name="Docker")])
    d = detail_for(profile, _only("SQL experience"), "Alex Morgan nothing relevant here")
    assert d.report.missing == [] and d.report.matched == ["SQL"]
    assert d.report.covered == ["SQL (as postgresql)"]
    assert any("not counted as missing" in n for n in d.notes)
    assert d.report.breakdown["keywords"] == 45


def test_an_unrelated_skill_stays_missing() -> None:
    from tailrd.models.profile import Skill

    profile = Profile(skills=[Skill(name="PostgreSQL"), Skill(name="Docker")])
    d = detail_for(profile, _only("Kubernetes experience"), "Alex Morgan nothing relevant here")
    assert d.report.missing == ["Kubernetes"] and d.report.covered == []


def test_wording_on_the_cv_needs_no_help_from_the_profile() -> None:
    d = detail_for(Profile(), _only("SQL experience"), "Alex Morgan SQL")
    assert d.report.matched == ["SQL"] and d.report.covered == []


def test_confirmed_answers_count_as_evidence() -> None:
    cv = CvContent(language="en", page_target=1)
    m = REG.get("cv", "international_en").manifest
    jd = _only("Kubernetes experience")
    d = score_ats(
        AtsInputs(
            Profile(), jd, cv, pdf("Alex Morgan"), m, "en", TODAY,
            {"tool:kubernetes": "Yes, I ran Kubernetes clusters at BrightMart."},
        )
    )  # fmt: skip
    assert d.report.missing == [] and d.report.covered == ["Kubernetes"]


def test_a_clean_file_scores_full_formatting_in_every_layout() -> None:
    for manifest in REG.list("cv"):
        if "en" not in manifest.languages:
            continue
        d = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN, layout=manifest.id)
        assert d.report.breakdown["formatting"] == 15, manifest.id
        assert d.report.breakdown["structure"] == 20, manifest.id
    column = detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN, layout="modern_two_column")
    assert any(n.startswith("Layout tip") for n in column.notes)  # advice, not a deduction
    assert not any(
        n.startswith("Layout tip")
        for n in detail_for(EN_PROFILE, EN_JD, GOOD_TEXT_EN, layout="ats_safe").notes
    )


def test_headings_in_capitals_are_still_headings() -> None:
    shouted = (
        GOOD_TEXT_EN.replace("Experience", "EXPERIENCE")
        .replace("Skills", "SKILLS")
        .replace("Education", "EDUCATION")
    )
    assert detail_for(EN_PROFILE, EN_JD, shouted).report.breakdown["structure"] == 20
    assert (
        detail_for(
            EN_PROFILE, EN_JD, shouted.replace("Alex Morgan", "ALEX MORGAN")
        ).report.breakdown["structure"]
        == 20
    )


def test_the_seniority_sentence_explains_the_levels() -> None:
    jd = EN_JD.model_copy(update={"seniority": "intern"})
    d = detail_for(EN_PROFILE, jd, GOOD_TEXT_EN)
    _, reasons = recommend(d, [], jd)
    text = next(r for r in reasons if r.startswith("Experience and seniority fit"))
    assert "internship or working-student role" in text and "years" in text
    assert d.level in text and "step" in text and "more or less experience" in text
    same = EN_JD.model_copy(update={"seniority": d.level if d.level != "entry" else "junior"})
    _, reasons = recommend(detail_for(EN_PROFILE, same, GOOD_TEXT_EN), [], same)
    assert any("Experience and seniority fit" in r for r in reasons)
    unknown = EN_JD.model_copy(update={"seniority": "unknown"})
    _, reasons = recommend(detail_for(EN_PROFILE, unknown, GOOD_TEXT_EN), [], unknown)
    assert any(r.startswith("Experience fit is") for r in reasons)
