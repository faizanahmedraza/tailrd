import json
from datetime import date
from pathlib import Path

import pytest

from tailrd.errors import LlmUnavailableError, VerificationError
from tailrd.generate.cv_writer import (
    CvDraft,
    SkillTranslation,
    assemble_cv,
    heuristic_draft,
    write_cv,
)
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.llm.payload import build_ledger
from tailrd.models.documents import CvContent, CvSection, Lang
from tailrd.models.profile import Certification, LanguageSkill, Skill
from tailrd.profile.rules import parse_with_rules

ROOT = Path(__file__).parent.parent.parent
TODAY = date(2026, 11, 10)
EN_PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
DE_PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
EN_JD = extract_jd((ROOT / "samples/jd_en.txt").read_text(encoding="utf-8"), None).jd
DE_JD = extract_jd((ROOT / "samples/jd_de.txt").read_text(encoding="utf-8"), None).jd


def draft_json(b1: str = "Built weekly Power BI sales dashboards for 12 store managers.") -> str:
    return json.dumps(
        {
            "summary": "Data analyst with 4 years of experience in retail analytics.",
            "summary_sources": ["summary"],
            "experience": [
                {"id": "exp-1", "relevance": 0.9, "bullets": [
                    {"text": b1, "source_ids": ["exp-1.b1"]},
                    {"text": "Cut report preparation from 6 hours to 1 hour with SQL and Python scripts.", "source_ids": ["exp-1.b2"]},
                ]},
                {"id": "exp-2", "relevance": 0.4, "bullets": [
                    {"text": "Maintained Excel and SQL reports on delivery performance.", "source_ids": ["exp-2.b1"]},
                ]},
            ],
            "education": [{"id": "edu-1", "relevance": 0.5}],
            "projects": [{"id": "proj-1", "relevance": 0.3}],
            "skills": ["Power BI", "SQL", "Python", "Tableau"],
            "certifications": ["cert-1"],
        }
    )  # fmt: skip


def exp_bullets(cv: CvContent) -> list[list[str]]:
    section = next(s for s in cv.sections if s.key == "experience")
    return [i.bullets for i in section.items]


def test_good_draft_is_assembled_from_profile_facts() -> None:
    llm = FakeLlmClient(lambda _r: draft_json())
    r = write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY)
    assert r.source == "llm" and r.repaired == 0 and r.warnings == []
    cv = r.cv
    exp = next(s for s in cv.sections if s.key == "experience")
    assert [(i.title, i.subtitle, i.location, i.start, i.end, i.open_end) for i in exp.items] == [
        ("Data Analyst", "BrightMart Ltd", "London", "2022-03", None, True),
        ("Junior Analyst", "Northfield Logistics", "Manchester", "2020-09", "2022-02", False),
    ]
    assert exp.items[0].bullets[0].startswith("Built weekly Power BI")
    assert exp.items[0].bullet_sources[0] == ["exp-1.b1"]
    skills = next(s for s in cv.sections if s.key == "skills")
    assert "Tableau" not in skills.items[0].text and skills.items[0].text.startswith(
        "Power BI, SQL, Python"
    )
    assert cv.page_target == 2  # senior role
    edu = next(s for s in cv.sections if s.key == "education").items[0]
    assert (edu.title, edu.subtitle, edu.text) == (
        "BSc Mathematics and Statistics",
        "University of Leeds",
        "2:1",
    )
    assert not any(s.key == "interests" for s in cv.sections)


def test_request_contains_ledger_and_job_but_no_personal_data() -> None:
    llm = FakeLlmClient(lambda _r: draft_json())
    write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY)
    req = llm.requests[0]
    assert req.task == "write" and "[exp-1.b2]" in req.user and "<job_posting>" in req.user
    assert "Write all CV text in English" in req.user
    for secret in ("Alex Morgan", "alex.morgan@example.com", "7700", "linkedin.com"):
        assert secret not in req.user


def test_fabrication_is_repaired_on_the_second_try() -> None:
    replies = iter(
        [draft_json("Built dashboards in Tableau used by 40 store managers."), draft_json()]
    )
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY)
    assert r.repaired == 1 and r.replaced == []
    assert "Tableau" not in " ".join(b for bullets in exp_bullets(r.cv) for b in bullets)
    assert (
        "previous answer contained claims" in llm.requests[1].user and "40" in llm.requests[1].user
    )


def test_persistent_fabrication_falls_back_to_original_wording() -> None:
    bad = draft_json("Built dashboards in Tableau used by 40 store managers.")
    llm = FakeLlmClient(lambda _r: bad)
    r = write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY)
    assert r.repaired == 2 and len(llm.requests) == 3
    assert (
        r.cv.sections[0].items[0].bullets[0]
        == "Built weekly sales dashboards in Power BI used by 12 store managers."
    )
    assert any("original wording used" in x for x in r.replaced)
    assert any("were not supported" in w for w in r.warnings)


def test_raise_mode_lists_the_unsupported_claims() -> None:
    llm = FakeLlmClient(lambda _r: draft_json("Led a team of 40 analysts."))
    with pytest.raises(VerificationError, match="40") as err:
        write_cv(EN_PROFILE, EN_JD, llm, "en", on_unresolved="raise", today=TODAY)
    assert "experience item 1 bullet 1" in err.value.detail


def test_unsupported_summary_is_replaced_by_profile_summary() -> None:
    data = json.loads(draft_json())
    data["summary"] = "Award-winning analyst with 15 years of experience."
    r = write_cv(EN_PROFILE, EN_JD, FakeLlmClient(lambda _r: json.dumps(data)), "en", today=TODAY)
    assert r.cv.summary == EN_PROFILE.summary and "summary" in r.replaced


AI_BULLET = "Spearheaded weekly Power BI sales dashboards for 12 store managers."


def test_stock_phrases_in_the_cv_are_sent_back_for_a_rewrite() -> None:
    replies = iter([draft_json(AI_BULLET), draft_json()])
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY)
    assert r.repaired == 1 and r.flags == [] and r.warnings == []
    assert exp_bullets(r.cv)[0][0].startswith("Built weekly Power BI")
    note = llm.requests[1].user
    assert "sounds like a template or an AI" in note and "Spearheaded" in note
    assert AI_BULLET in note and "previous answer contained claims" not in note


def test_stubborn_stock_phrase_stays_and_is_reported() -> None:
    llm = FakeLlmClient(lambda _r: draft_json(AI_BULLET))
    r = write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY)
    assert r.repaired == 2 and len(llm.requests) == 3 and r.replaced == []
    assert [f.text for f in r.flags] == ["Spearheaded"]
    assert r.flags[0].describe().startswith(f'Data Analyst at BrightMart Ltd: "{AI_BULLET}"')
    assert (
        f'CV, Data Analyst at BrightMart Ltd: "{AI_BULLET}" Replace "Spearheaded" '
        "(AI-sounding word; use 'led' or 'started')." in r.warnings
    )


def test_style_check_leaves_the_candidates_own_wording_alone() -> None:
    profile = EN_PROFILE.model_copy(deep=True)
    profile.experience[0].bullets[0].text = AI_BULLET
    r = write_cv(profile, EN_JD, None, "en", today=TODAY)
    assert r.source == "rules" and r.flags == []
    assert AI_BULLET in [b for bullets in exp_bullets(r.cv) for b in bullets]


def test_cv_check_skips_words_with_a_plain_technical_meaning() -> None:
    from tailrd.generate.humanizer import scan_phrases

    line = ["Orchestrated container deployments on Kubernetes."]
    assert scan_phrases(line, "en") and not scan_phrases(line, "en", cv=True)


def test_no_llm_uses_candidates_own_wording_ordered_by_relevance() -> None:
    r = write_cv(EN_PROFILE, EN_JD, None, "en", today=TODAY)
    assert r.source == "rules" and any("No AI model" in w for w in r.warnings)
    first = exp_bullets(r.cv)[0]
    assert first[-1].startswith("Combined 3 source systems")  # least relevant last
    assert set(first) == {b.text for b in EN_PROFILE.experience[0].bullets}
    assert r.cv.summary != EN_PROFILE.summary  # rewritten for this job from real facts
    assert r.cv.summary and "with experience in" in r.cv.summary and not r.replaced
    assert EN_PROFILE.experience[0].title in r.cv.summary

    def boom(_r: LlmRequest) -> str:
        raise LlmUnavailableError("The AI provider is down.")

    r = write_cv(EN_PROFILE, EN_JD, FakeLlmClient(boom), "en", today=TODAY)
    assert r.source == "rules" and any("down" in w for w in r.warnings)


def test_order_chronological_or_by_relevance() -> None:
    llm = FakeLlmClient(lambda _r: draft_json().replace('"relevance": 0.9', '"relevance": 0.1'))
    chrono = write_cv(EN_PROFILE, EN_JD, llm, "en", order="chronological", today=TODAY).cv
    relevant = write_cv(EN_PROFILE, EN_JD, llm, "en", order="relevance", today=TODAY).cv
    assert [i.subtitle for i in chrono.sections[0].items] == [
        "BrightMart Ltd",
        "Northfield Logistics",
    ]
    assert [i.subtitle for i in relevant.sections[0].items] == [
        "Northfield Logistics",
        "BrightMart Ltd",
    ]


def test_german_cv_labels_and_page_target() -> None:
    r = write_cv(DE_PROFILE, DE_JD, None, "de", include_interests=True, today=TODAY)
    langs = next(s for s in r.cv.sections if s.key == "languages")
    assert [(i.title, i.text) for i in langs.items] == [
        ("Deutsch", "Muttersprache"),
        ("Englisch", "C1"),
    ]
    assert any(s.key == "interests" for s in r.cv.sections)
    assert r.cv.page_target == 1  # mid role, 5.7 years


def test_heuristic_projects_and_skills_are_capped_and_ordered() -> None:
    d = heuristic_draft(EN_PROFILE, EN_JD)
    assert d.skills[0] in {"Python", "SQL", "pandas", "Power BI", "dbt"} and len(d.projects) <= 2


def test_strict_mode_copies_the_profile_without_asking_a_model() -> None:
    llm = FakeLlmClient(lambda _r: draft_json())
    r = write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY, strict=True)
    assert llm.requests == [] and r.source == "rules"
    assert any("copy of your profile" in w for w in r.warnings)
    assert r.cv.summary == EN_PROFILE.summary and not r.replaced
    # every bullet of every job, in the stored order
    assert [b for items in exp_bullets(r.cv) for b in items][:3] == [
        b.full_text for b in EN_PROFILE.experience[0].bullets
    ][:3]
    assert [len(items) for items in exp_bullets(r.cv)] == [
        len(e.bullets) for e in EN_PROFILE.experience
    ]
    skills = next(s for s in r.cv.sections if s.key == "skills")
    shown = [n.strip() for i in skills.items for n in i.text.split(",")]
    assert len(shown) == len(EN_PROFILE.skills) and set(shown) == {
        s.name for s in EN_PROFILE.skills
    }


def test_tailored_mode_is_the_default() -> None:
    r = write_cv(EN_PROFILE, EN_JD, None, "en", today=TODAY)
    assert not any("copy of your profile" in w for w in r.warnings)


def _with_projects(n: int):  # type: ignore[no-untyped-def]
    from tailrd.profile.edit import add_item

    profile = EN_PROFILE
    for i in range(n):
        profile = add_item(
            profile,
            "projects",
            {"name": f"Project {i}", "description": "Dashboards in Power BI" if i == 4 else "Misc"},
        )
    return profile


def test_a_tailored_cv_shows_at_most_the_three_best_projects() -> None:
    profile = _with_projects(6)
    r = write_cv(profile, EN_JD, None, "en", today=TODAY)
    projects = next(s for s in r.cv.sections if s.key == "projects")
    assert len(projects.items) == 3
    assert "Project 4" in [i.title for i in projects.items]  # the one that fits the job is kept


def test_a_strict_copy_keeps_every_project() -> None:
    profile = _with_projects(6)
    r = write_cv(profile, EN_JD, None, "en", today=TODAY, strict=True)
    projects = next(s for s in r.cv.sections if s.key == "projects")
    assert [i.title for i in projects.items] == [p.name for p in profile.projects]
    assert len(projects.items) == 7


def test_certifications_can_be_left_out() -> None:
    with_certs = write_cv(EN_PROFILE, EN_JD, None, "en", today=TODAY)
    without = write_cv(EN_PROFILE, EN_JD, None, "en", today=TODAY, include_certifications=False)
    assert any(s.key == "certifications" for s in with_certs.cv.sections)
    assert not any(s.key == "certifications" for s in without.cv.sections)


def test_language_names_are_written_in_the_cv_language() -> None:
    en = write_cv(DE_PROFILE, DE_JD, None, "en", today=TODAY)
    de = write_cv(DE_PROFILE, DE_JD, None, "de", today=TODAY)
    names_en = [i.title for i in next(s for s in en.cv.sections if s.key == "languages").items]
    names_de = [i.title for i in next(s for s in de.cv.sections if s.key == "languages").items]
    assert names_en == ["German", "English"] and names_de == ["Deutsch", "Englisch"]


def _skill_names(result) -> list[str]:  # type: ignore[no-untyped-def]
    section = next(s for s in result.cv.sections if s.key == "skills")
    return [n.strip() for i in section.items for n in i.text.split(",")]


def test_skills_the_work_backs_up_are_added_automatically() -> None:
    profile = EN_PROFILE.model_copy(
        update={"skills": [s for s in EN_PROFILE.skills if s.name.casefold() != "sql"]}
    )
    assert "SQL" in " ".join(b.text for e in profile.experience for b in e.bullets)  # the evidence
    tailored = write_cv(profile, EN_JD, None, "en", today=TODAY)
    assert "SQL" in _skill_names(tailored)
    assert "SQL" not in _skill_names(write_cv(profile, EN_JD, None, "en", today=TODAY, strict=True))
    assert len(_skill_names(tailored)) <= 14


def test_nothing_is_added_that_the_candidate_never_mentioned() -> None:
    profile = EN_PROFILE.model_copy(update={"skills": [], "projects": []})
    jd = EN_JD.model_copy(update={"keywords": [*EN_JD.keywords, "Kubernetes", "Terraform"]})
    names = [n.casefold() for n in _skill_names(write_cv(profile, jd, None, "en", today=TODAY))]
    assert "kubernetes" not in names and "terraform" not in names


def _grouped(names_by_category: dict[str, list[str]], chosen: list[str]) -> dict[str, list[str]]:
    from tailrd.generate.cv_writer import CvDraft, assemble_cv
    from tailrd.llm.payload import build_ledger
    from tailrd.models.profile import Skill

    skills = [Skill(name=n, category=c) for c, ns in names_by_category.items() for n in ns]
    profile = EN_PROFILE.model_copy(update={"skills": skills})
    cv = assemble_cv(
        profile, CvDraft(skills=chosen), "en", EN_JD, build_ledger(profile), today=TODAY
    )
    section = next(s for s in cv.sections if s.key == "skills")
    return {i.title: [n.strip() for n in i.text.split(",")] for i in section.items}


def test_a_short_heading_is_filled_only_with_skills_that_fit() -> None:
    # The job asks for Power BI and SQL; pandas is backed by the work, FPGA is not.
    groups = _grouped({"Data": ["Power BI", "SQL", "FPGA", "pandas"]}, ["Power BI", "SQL"])
    assert groups["Data"] == ["Power BI", "SQL", "pandas"]


def test_one_match_does_not_pull_unrelated_skills_into_the_cv() -> None:
    groups = _grouped({"Network": ["SQL", "OpenShift", "BGP", "SAP"]}, ["SQL"])
    assert groups["Network"] == ["SQL"]


def test_a_skill_the_job_asks_for_still_fills_a_short_heading() -> None:
    groups = _grouped({"Data": ["SQL", "BGP", "Power BI"]}, ["SQL"])
    assert groups["Data"] == ["SQL", "Power BI"]


def test_a_skill_heading_shows_at_most_thirteen() -> None:
    names = [f"Tool{n}" for n in range(20)]
    assert len(_grouped({"Tools": names}, names)["Tools"]) == 13


def test_further_skills_is_always_the_last_heading() -> None:
    # a heading of that name from the profile itself, listed first
    groups = _grouped(
        {"Weitere Kenntnisse": ["Git", "Linux", "Bash"], "Full Stack": ["React", "Node.js", "SQL"]},
        ["Git", "React"],
    )
    assert list(groups)[-1] == "Further skills" and next(iter(groups)) == "Full Stack"
    # the skills added because the work backs them up
    groups = _grouped(
        {"Cat A": ["Power BI", "Tableau", "Excel"], "Cat B": ["Python", "R", "Go"]},
        ["Power BI", "Python"],
    )
    assert "Further skills" in groups and list(groups)[-1] == "Further skills"


def test_at_most_six_skill_categories_are_kept_prioritising_jd_matches() -> None:
    by_cat = {f"Other {i}": [f"Misc{i}A", f"Misc{i}B", f"Misc{i}C"] for i in range(1, 8)}
    by_cat["Analytics"] = ["Power BI", "SQL", "Python"]
    chosen = [n for ns in by_cat.values() for n in ns]
    groups = _grouped(by_cat, chosen)
    assert len(groups) == 6
    assert next(iter(groups)) == "Analytics"


def test_verified_skill_translations_render_german_wording_and_block_unbacked_swaps() -> None:
    from tailrd.generate.cv_writer import CvDraft, SkillTranslation, assemble_cv
    from tailrd.llm.payload import build_ledger
    from tailrd.models.profile import Skill
    from tailrd.skills import similar_hit

    skills = [
        Skill(name="Software Architecture", category="Engineering"),
        Skill(name="Python", category="Engineering"),
        Skill(name="Cybersecurity", category="Engineering"),
    ]
    profile = EN_PROFILE.model_copy(update={"skills": skills})
    draft = CvDraft(
        skills=["Software Architecture", "Python", "Cybersecurity"],
        skill_translations=[
            SkillTranslation(source="Software Architecture", label="Softwarearchitektur"),
            SkillTranslation(source="Cybersecurity", label="IT-Sicherheit"),
            # Unbacked swap to a different canonical technology must be rejected
            SkillTranslation(source="Python", label="Java"),
            # Source not in profile must be ignored
            SkillTranslation(source="Kubernetes", label="Container-Orchestrierung"),
        ],
    )
    cv = assemble_cv(profile, draft, "de", EN_JD, build_ledger(profile), today=TODAY)
    section = next(s for s in cv.sections if s.key == "skills")
    text = ", ".join(item.text for item in section.items)
    assert "Softwarearchitektur" in text
    assert "IT-Sicherheit" in text
    assert "Python" in text and "Java" not in text
    assert "Container-Orchestrierung" not in text
    # Deterministic EN<->DE matching in skills.py also recognizes equivalents
    assert similar_hit("Softwarearchitektur", "Experience in Software Architecture") is not None
    assert similar_hit("IT-Sicherheit", "Strong Cybersecurity background") is not None


def test_english_cv_translates_german_skills_categories_and_blocks_german_leaks() -> None:
    from tailrd.generate.cv_writer import CvDraft, SkillTranslation, assemble_cv, evidenced_skills
    from tailrd.llm.payload import build_ledger
    from tailrd.models.jd import JobDescription
    from tailrd.models.profile import Skill

    skills = [
        Skill(name="Datenanalyse", category="Datenbanken"),
        Skill(name="Softwarearchitektur", category="Programmiersprachen"),
        Skill(name="Python", category="Programmiersprachen"),
        Skill(name="Künstliche Intelligenz", category="Programmiersprachen"),
    ]
    profile = EN_PROFILE.model_copy(update={"skills": skills})
    de_jd = JobDescription(
        company="Isarwerk GmbH",
        role_title="KI-Ingenieur (m/w/d)",
        job_id="IW-9",
        language="de",
        keywords=["Datenanalyse", "Softwarearchitektur", "Sonderprüfung"],
        raw_text="Wir suchen Datenanalyse, Softwarearchitektur und Python.",
    )
    draft = CvDraft(
        skills=["Datenanalyse", "Softwarearchitektur", "Python", "Künstliche Intelligenz"],
        skill_translations=[
            # Even if an LLM accidentally returns a German label for an English CV, it must be translated/blocked
            SkillTranslation(source="Datenanalyse", label="Datenanalyse"),
        ],
    )
    cv = assemble_cv(profile, draft, "en", de_jd, build_ledger(profile), today=TODAY)
    section = next(s for s in cv.sections if s.key == "skills")
    titles = [item.title for item in section.items]
    text = ", ".join(item.text for item in section.items)
    assert "Databases" in titles and "Datenbanken" not in titles
    assert "Programming Languages" in titles and "Programmiersprachen" not in titles
    assert "Data Analysis" in text and "Datenanalyse" not in text
    assert "Software Architecture" in text and "Softwarearchitektur" not in text
    assert "Artificial Intelligence" in text and "Künstliche Intelligenz" not in text
    # Evidenced skills from a German JD must never inject raw German words into an English CV
    extras = evidenced_skills(profile, de_jd, [], lang="en")
    assert all(w not in extras for w in ("Datenanalyse", "Softwarearchitektur", "Sonderprüfung"))


def test_all_cv_layout_manifests_use_chronological_order() -> None:
    from tailrd.render.engine import TemplateRegistry

    registry = TemplateRegistry()
    cv_layouts = registry.list("cv")
    assert cv_layouts
    for manifest in cv_layouts:
        assert manifest.experience_order == "chronological", manifest.id


def test_tech_roles_automatically_include_profile_ai_and_agentic_skills() -> None:
    from tailrd.generate.cv_writer import CvDraft, assemble_cv
    from tailrd.llm.payload import build_ledger
    from tailrd.models.jd import JobDescription
    from tailrd.models.profile import Skill

    skills = [
        Skill(name="React", category="Full-Stack"),
        Skill(name="TypeScript", category="Full-Stack"),
        Skill(name="Node.js", category="Full-Stack"),
        Skill(name="LangGraph", category="Agentic AI & LLM Systems"),
        Skill(name="AI Agents", category="Agentic AI & LLM Systems"),
        Skill(name="RAG & Vector Databases", category="Agentic AI & LLM Systems"),
        Skill(name="PyTorch", category="AI / ML"),
        Skill(name="TensorFlow", category="AI / ML"),
        Skill(name="scikit-learn", category="AI / ML"),
    ]
    profile = EN_PROFILE.model_copy(update={"skills": skills})
    fs_jd = JobDescription(
        company="WebCo",
        role_title="Full-Stack Software Engineer",
        job_id="FS-1",
        language="en",
        keywords=["React", "TypeScript", "Node.js"],
        raw_text="Build web apps with React, TypeScript, and Node.js.",
    )
    # Even if the draft only picked Full-Stack skills, AI/ML & Agentic categories must be included
    draft = CvDraft(skills=["React", "TypeScript", "Node.js"])
    cv = assemble_cv(profile, draft, "en", fs_jd, build_ledger(profile), today=TODAY)
    section = next(s for s in cv.sections if s.key == "skills")
    titles = [item.title for item in section.items]
    text = ", ".join(item.text for item in section.items)
    assert "Full-Stack" in titles
    assert "Agentic AI & LLM Systems" in titles and "LangGraph" in text
    assert "AI / ML" in titles and "PyTorch" in text


def test_uncategorized_skills_join_further_skills_when_other_skills_have_categories() -> None:
    from tailrd.generate.cv_writer import CvDraft, assemble_cv
    from tailrd.llm.payload import build_ledger
    from tailrd.models.profile import Skill

    skills = [
        Skill(name="Python", category="AI / ML"),
        Skill(name="PyTorch", category="AI / ML"),
        Skill(name="scikit-learn", category="AI / ML"),
        Skill(name="DuckDB", category=""),
        Skill(name="Apache Parquet", category=""),
    ]
    profile = EN_PROFILE.model_copy(update={"skills": skills})
    draft = CvDraft(skills=["Python", "DuckDB", "Apache Parquet", "PyTorch"])
    cv = assemble_cv(profile, draft, "en", EN_JD, build_ledger(profile), today=TODAY)
    section = next(s for s in cv.sections if s.key == "skills")
    assert all(item.title for item in section.items)
    assert section.items[-1].title == "Further skills"
    assert "DuckDB" in section.items[-1].text and "Apache Parquet" in section.items[-1].text


def test_optional_experience_is_skipped_when_irrelevant_and_kept_when_relevant() -> None:
    from tailrd.generate.letter_writer import write_letter
    from tailrd.llm.payload import build_ledger
    from tailrd.models.jd import JobDescription
    from tailrd.models.profile import Bullet, Experience, PartialDate

    barista = Experience(
        id="exp-9",
        company="Corner Cafe",
        title="Barista",
        start=PartialDate(year=2025, month=1),
        end=PartialDate(year=2025, month=6),
        bullets=[Bullet(text="Prepared espresso drinks and trained new cafe staff.")],
        include="if_relevant",
    )
    profile = EN_PROFILE.model_copy(update={"experience": [*EN_PROFILE.experience, barista]})

    # Ledger marks only the optional role
    ledger_text = build_ledger(profile).render()
    assert "[optional: include only if relevant to this job]" in ledger_text
    assert "exp-1] " in ledger_text and "optional" not in ledger_text.splitlines()[1].lower()

    # Heuristic / no-AI run for a data/analytics JD skips the unrelated Barista role
    res_data = write_cv(profile, EN_JD, None, "en", today=TODAY)
    exp_sec = next(s for s in res_data.cv.sections if s.key == "experience")
    assert all(item.subtitle != "Corner Cafe" for item in exp_sec.items)
    assert any("Skipped optional experience" in w and "Corner Cafe" in w for w in res_data.warnings)
    assert "Barista" not in (res_data.cv.summary or "")
    # Template cover letter also skips the unrelated optional role
    assert all(
        "Corner Cafe" not in p for p in write_letter(profile, EN_JD, None, "en").letter.paragraphs
    )

    # Strict mode still respects the explicit if_relevant tag
    res_strict = write_cv(profile, EN_JD, None, "en", today=TODAY, strict=True)
    strict_exp = next(s for s in res_strict.cv.sections if s.key == "experience")
    assert all(item.subtitle != "Corner Cafe" for item in strict_exp.items)

    # For a cafe / barista posting, the optional role IS included
    cafe_jd = JobDescription(
        company="Roast House",
        role_title="Lead Barista",
        job_id="BAR-1",
        language="en",
        keywords=["Espresso", "Coffee", "Customer Service"],
        raw_text="Looking for a Lead Barista to prepare espresso drinks and train staff.",
    )
    res_cafe = write_cv(profile, cafe_jd, None, "en", today=TODAY)
    cafe_exp = next(s for s in res_cafe.cv.sections if s.key == "experience")
    assert any(item.subtitle == "Corner Cafe" for item in cafe_exp.items)
    assert not any("Skipped optional experience" in w for w in res_cafe.warnings)


def test_optional_experience_respects_llm_omission_and_relevance() -> None:
    from tailrd.models.profile import Bullet, Experience, PartialDate

    side_job = Experience(
        id="exp-9",
        company="SideGig Shop",
        title="Store Assistant",
        start=PartialDate(year=2024, month=1),
        end=PartialDate(year=2024, month=6),
        bullets=[Bullet(text="Restocked shelves and assisted shoppers.")],
        include="if_relevant",
    )
    profile = EN_PROFILE.model_copy(update={"experience": [*EN_PROFILE.experience, side_job]})

    # LLM omits exp-9 -> must stay omitted (no fallback forcing it back in)
    llm_omit = FakeLlmClient(lambda _r: draft_json())
    res_omit = write_cv(profile, EN_JD, llm_omit, "en", today=TODAY)
    exp_omit = next(s for s in res_omit.cv.sections if s.key == "experience")
    assert all(item.subtitle != "SideGig Shop" for item in exp_omit.items)
    assert any("SideGig Shop" in w for w in res_omit.warnings)

    # LLM includes exp-9 with low relevance (< 0.5) -> still skipped
    low_rel = json.loads(draft_json())
    low_rel["experience"].append(
        {
            "id": "exp-9",
            "relevance": 0.2,
            "bullets": [
                {"text": "Restocked shelves and assisted shoppers.", "source_ids": ["exp-9.b1"]}
            ],
        }
    )
    res_low = write_cv(
        profile, EN_JD, FakeLlmClient(lambda _r: json.dumps(low_rel)), "en", today=TODAY
    )
    exp_low = next(s for s in res_low.cv.sections if s.key == "experience")
    assert all(item.subtitle != "SideGig Shop" for item in exp_low.items)

    # LLM includes exp-9 with high relevance (>= 0.5) -> kept
    high_rel = json.loads(draft_json())
    high_rel["experience"].append(
        {
            "id": "exp-9",
            "relevance": 0.8,
            "bullets": [
                {"text": "Restocked shelves and assisted shoppers.", "source_ids": ["exp-9.b1"]}
            ],
        }
    )
    res_high = write_cv(
        profile, EN_JD, FakeLlmClient(lambda _r: json.dumps(high_rel)), "en", today=TODAY
    )
    exp_high = next(s for s in res_high.cv.sections if s.key == "experience")
    assert any(item.subtitle == "SideGig Shop" for item in exp_high.items)


def _proven_profile():  # type: ignore[no-untyped-def]
    from tailrd.models.profile import Skill

    proven = ["Python", "SQL", "pandas", "Power BI", "Docker", "Redis", "Kafka", "Terraform"]
    first, *rest = EN_PROFILE.experience
    skills = [Skill(name=n, category="Tools") for n in [*proven, "FPGA", "Tableau"]]
    jobs = [first.model_copy(update={"technologies": proven}), *rest]
    return EN_PROFILE.model_copy(update={"skills": skills, "experience": jobs})


def test_an_unproven_skill_is_listed_only_when_the_job_asks_for_it() -> None:
    from tailrd.generate.cv_writer import CvDraft

    profile = _proven_profile()
    draft = CvDraft(skills=[s.name for s in profile.skills]).model_dump_json()
    jd = EN_JD.model_copy(update={"keywords": ["Python", "SQL"], "raw_text": "Python and SQL."})
    result = write_cv(profile, jd, FakeLlmClient(lambda _: draft), "en", today=TODAY)
    assert "FPGA" not in _skill_names(result) and "Kafka" in _skill_names(result)
    assert any("left out" in w and "FPGA" in w for w in result.warnings)

    asks = jd.model_copy(update={"raw_text": "Python, SQL and FPGA."})
    result = write_cv(profile, asks, FakeLlmClient(lambda _: draft), "en", today=TODAY)
    assert "FPGA" in _skill_names(result)


def test_headings_the_job_does_not_need_are_left_out() -> None:
    groups = _grouped(
        {"Data": ["SQL"], "BI": ["Power BI"], "Code": ["pandas"], "Vehicles": ["CAN bus", "UWB"]},
        ["SQL", "Power BI", "pandas", "CAN bus", "UWB"],
    )
    assert "Vehicles" not in groups and {"Data", "BI", "Code"} <= set(groups)


def test_long_project_technology_lists_keep_what_the_job_asks_for() -> None:
    from tailrd.generate.cv_writer import _project_tech

    names = [f"Tool{n}" for n in range(12)] + ["SQL"]
    kept = _project_tech(names, EN_JD)
    assert len(kept) == 8 and kept[-1] == "SQL" and kept[:2] == ["Tool0", "Tool1"]
    assert _project_tech(names[:8], EN_JD) == names[:8]


def test_point_clouds_do_not_count_as_cloud_experience() -> None:
    from tailrd.generate.cv_writer import _score

    assert _score("Point Cloud Registration", ["Cloud"]) == 0
    assert _score("Point Cloud Registration", ["Point Cloud Registration"]) == 1
    assert _score("AWS", ["Cloud"]) == 1


def _labelled_cv(lang: Lang, title: str, category: str, cert: str, pairs: list[tuple[str, str]],
                 *, strict: bool = False) -> dict[str, CvSection]:  # fmt: skip
    job = EN_PROFILE.experience[0].model_copy(update={"title": title, "location": "Munich"})
    profile = EN_PROFILE.model_copy(
        update={
            "experience": [job],
            "skills": [Skill(name="Order packing", category=category)],
            "certifications": [Certification(id="cert-1", name=cert)],
        }
    )
    draft = CvDraft(
        skills=["Order packing"],
        label_translations=[SkillTranslation(source=s, label=x) for s, x in pairs],
    )
    cv = assemble_cv(profile, draft, lang, EN_JD, build_ledger(profile), today=TODAY, strict=strict)
    return {s.key: s for s in cv.sections}


def test_titles_headings_and_places_follow_the_cv_language() -> None:
    pairs = [
        ("Warehouse Employee", "Lagermitarbeiter"),
        ("Warehouse", "Lager"),
        ("Gesundheitszeugnis (food hygiene certificate)", "Gesundheitszeugnis"),
    ]
    stored = (pairs[0][0], pairs[1][0], pairs[2][0])
    cv = _labelled_cv("de", *stored, pairs)
    job = cv["experience"].items[0]
    assert (job.title, job.location) == ("Lagermitarbeiter", "München")
    assert cv["skills"].items[0].title == "Lager"
    assert cv["certifications"].items[0].title == "Gesundheitszeugnis"
    # a plain copy of the profile stays one
    copy = _labelled_cv("de", *stored, pairs, strict=True)
    assert copy["experience"].items[0].title == "Warehouse Employee"
    # and the other way round
    en = _labelled_cv("en", "Lagermitarbeiter", "Lager", "Staplerschein", [
        ("Lagermitarbeiter", "Warehouse Employee"), ("Lager", "Warehouse"),
        ("Staplerschein", "Forklift licence"),
    ])  # fmt: skip
    assert en["experience"].items[0].title == "Warehouse Employee"
    assert en["skills"].items[0].title == "Warehouse"
    assert en["certifications"].items[0].title == "Forklift licence"


@pytest.mark.parametrize(
    ("source", "label", "kept"),
    [
        ("Restaurant Employee", "Restaurantleiter", False),
        ("Warehouse Employee", "Fachkraft für Lagerlogistik", False),
        ("Software Engineering Intern", "Softwareentwickler", False),
        ("Junior Analyst", "Analyst", False),
        ("Developer", "Python-Entwickler", False),
        ("Developer", "Entwickler seit 2015", False),
        ("Team Lead", "Teamleiter", True),
        ("Chef", "Koch", True),
        ("Kitchen Helper", "Küchenhilfe", True),
        ("Working Student", "Werkstudent", True),
    ],
)
def test_a_translated_title_never_changes_what_the_job_was(
    source: str, label: str, kept: bool
) -> None:
    cv = _labelled_cv("de", source, "Warehouse", "Cert", [(source, label)])
    assert cv["experience"].items[0].title == (label if kept else source)


@pytest.mark.parametrize(
    ("label", "expected"),
    [("Verhandlungssicher / C1", "Verhandlungssicher / C1"), ("Muttersprache / C2", None)],
)
def test_a_language_level_is_translated_but_keeps_its_code(
    label: str, expected: str | None
) -> None:
    stored = "Full Professional Proficiency / C1"
    profile = EN_PROFILE.model_copy(
        update={"languages": [LanguageSkill(language="English", level=stored)]}
    )
    draft = CvDraft(label_translations=[SkillTranslation(source=stored, label=label)])
    cv = assemble_cv(profile, draft, "de", EN_JD, build_ledger(profile), today=TODAY)
    row = next(s for s in cv.sections if s.key == "languages").items[0]
    assert (row.title, row.text) == ("Englisch", expected or stored)


def test_the_model_is_asked_for_the_printed_labels() -> None:
    llm = FakeLlmClient(lambda _r: draft_json())
    write_cv(EN_PROFILE, EN_JD, llm, "de", today=TODAY)
    asked = llm.requests[0].user.split("`label_translations`")[1]
    assert "- Data Analyst" in asked and "- Junior Analyst" in asked


def test_a_bullet_copied_from_the_posting_is_written_again() -> None:
    copied = "Build and maintain dashboards in Power BI for store and regional managers."
    replies = iter([draft_json(copied), draft_json()])
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_cv(EN_PROFILE, EN_JD, llm, "en", today=TODAY)
    assert r.repaired == 1 and r.warnings == []
    assert "copied from the posting" in llm.requests[1].user
