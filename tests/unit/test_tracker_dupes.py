from datetime import date
from pathlib import Path

from tailrd.jd.dupes import find_duplicate, jd_hash
from tailrd.jd.extractor import extract_jd
from tailrd.models.application import Application
from tailrd.tracker.repo import TrackerRepo

SAMPLE = (Path(__file__).parent.parent.parent / "samples" / "jd_en.txt").read_text(encoding="utf-8")


def test_hash_ignores_case_spacing_punctuation() -> None:
    assert jd_hash("Senior  Data Analyst!\nLondon") == jd_hash("senior data analyst - london")
    assert jd_hash("a") != jd_hash("b")


def test_duplicate_by_text_and_by_company_role(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "tailrd.db")
    jd = extract_jd(SAMPLE, None).jd
    assert find_duplicate(repo, jd) is None

    saved = repo.add(
        Application(
            company=jd.company, role=jd.role_title, job_id=jd.job_id, jd_hash=jd_hash(jd.raw_text)
        )
    )
    assert saved.id == 1
    dup = find_duplicate(repo, jd)
    assert dup is not None and dup.id == 1

    edited = extract_jd(SAMPLE + "\nWe also offer free coffee for all colleagues.", None).jd
    assert edited.raw_text != jd.raw_text
    dup2 = find_duplicate(repo, edited)  # same company and title, different text
    assert dup2 is not None and dup2.id == 1

    other = jd.model_copy(
        update={"company": "Other Ltd", "raw_text": "something completely different"}
    )
    assert find_duplicate(repo, other) is None


def test_repo_status_notes_and_filter(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    a = repo.add(Application(company="A", role="R", job_id="1", jd_hash="h1"))
    repo.add(Application(company="B", role="R", job_id="2", jd_hash="h2"))
    repo.update(a.id or 0, status="applied", notes="sent by email", applied_on=date(2026, 11, 10))
    got = repo.get(a.id or 0)
    assert got and got.status == "applied" and got.notes == "sent by email"
    assert got.applied_on == date(2026, 11, 10)
    assert [x.company for x in repo.list_all("applied")] == ["A"]
    assert [x.company for x in repo.list_all()] == ["B", "A"]
    assert repo.get(99) is None


def test_values_are_parameterised(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    repo.add(
        Application(company="x'); DROP TABLE applications;--", role="R", job_id="1", jd_hash="h")
    )
    assert len(repo.list_all()) == 1
