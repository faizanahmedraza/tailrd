from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from tailrd.output.writer import DocFile, archive_dir, person_part, write_outputs


def run(
    out: Path,
    langs: tuple[str, ...] = ("en",),
    company: str = "Isarwerk Software GmbH",
    pdf: bytes = b"%PDF-1",
    role: str = "Data Engineer (m/w/d)",
    job_id: str = "IW-2026-118",
):  # type: ignore[no-untyped-def]
    docs = [DocFile(kind, lang, pdf + lang.encode()) for lang in langs for kind in ("cv", "letter")]  # type: ignore[arg-type]
    return write_outputs(
        out, company=company, full_name="Lena Schneider", role=role, job_id=job_id,
        docs=docs, analyses={lang: f"# Analysis {lang}" for lang in langs}, jd_text="job text",  # type: ignore[misc]
    )  # fmt: skip


def names(paths: list[Path]) -> list[str]:
    return sorted(p.name for p in paths)


def test_the_folder_is_role_and_job_id_under_the_company(tmp_path: Path) -> None:
    res = run(tmp_path)
    assert res.archive_dir == tmp_path / "Isarwerk-Software-GmbH" / "Data-Engineer_IW-2026-118"
    assert names(res.archive) == sorted(
        [
            "Lena_Schneider_CV_Data-Engineer.pdf",
            "Lena_Schneider_CoverLetter_Data-Engineer.pdf",
            "analysis.md",
            "jd.txt",
        ]
    )
    assert names(res.upload_ready) == [
        "CV_Lena_Schneider.pdf",
        "CoverLetter_Lena_Schneider.pdf",
    ]
    assert all(p.parent == tmp_path / "Isarwerk-Software-GmbH" for p in res.upload_ready)
    assert not [p for p in tmp_path.iterdir() if p.is_file()]  # nothing in the output folder itself
    assert (res.archive_dir / "jd.txt").read_text(encoding="utf-8") == "job text"


def test_without_a_job_id_the_folder_is_just_the_role(tmp_path: Path) -> None:
    res = run(tmp_path, job_id="")
    assert res.archive_dir.name == "Data-Engineer"
    assert "Lena_Schneider_CV_Data-Engineer.pdf" in names(res.archive)
    assert archive_dir(tmp_path, "Acme", "", "").name == "job"


def test_long_role_is_kept(tmp_path: Path) -> None:
    # Short test name and no job id: the full role only fits while the path is below 260.
    res = run(tmp_path, role="Principal Engineer AI-Enabled Embedded Systems (m/w/d)", job_id="")
    assert "Lena_Schneider_CV_Principal-Engineer-AI-Enabled-Embedded-Systems.pdf" in names(
        res.archive
    )
    assert "Lena_Schneider_CoverLetter_Principal-Engineer-AI-Enabled-Embedded-Systems.pdf" in names(
        res.archive
    )
    assert names(res.upload_ready) == ["CV_Lena_Schneider.pdf", "CoverLetter_Lena_Schneider.pdf"]


def test_both_languages_suffix_every_document_in_both_places(tmp_path: Path) -> None:
    res = run(tmp_path, ("de", "en"))
    assert names(res.upload_ready) == [
        "CV_Lena_Schneider_DE.pdf",
        "CV_Lena_Schneider_EN.pdf",
        "CoverLetter_Lena_Schneider_DE.pdf",
        "CoverLetter_Lena_Schneider_EN.pdf",
    ]
    archived = names(res.archive)
    assert (
        sum(n.endswith("_DE.pdf") for n in archived) == 2
        and sum(n.endswith("_EN.pdf") for n in archived) == 2
    )
    assert "analysis_DE.md" in archived and "analysis_EN.md" in archived and "jd.txt" in archived


def test_a_new_run_rewrites_the_same_folder_and_removes_what_it_no_longer_makes(
    tmp_path: Path,
) -> None:
    first = run(tmp_path, ("de", "en"), pdf=b"%PDF-old")
    second = run(tmp_path, ("en",), pdf=b"%PDF-new")
    assert second.archive_dir == first.archive_dir
    files = sorted(p.name for p in second.archive_dir.iterdir())
    assert files == sorted(names(second.archive))  # the DE files and analysis_*.md are gone
    assert not any(n.endswith("_DE.pdf") for n in files)
    assert second.upload_ready[0].read_bytes().startswith(b"%PDF-new")
    assert not [p for p in tmp_path.rglob("*.tmp")]


def test_another_role_gets_its_own_folder(tmp_path: Path) -> None:
    one = run(tmp_path, role="Data Engineer")
    two = run(tmp_path, role="Backend Developer")
    assert one.archive_dir != two.archive_dir
    company_dir = tmp_path / "Isarwerk-Software-GmbH"
    assert len([p for p in company_dir.iterdir() if p.is_dir()]) == 2
    assert "Lena_Schneider_CV_Data-Engineer.pdf" in names(one.archive)
    assert "Lena_Schneider_CV_Backend-Developer.pdf" in names(two.archive)


def test_hostile_names_stay_inside_output(tmp_path: Path) -> None:
    res = run(
        tmp_path,
        company="../../Windows/System32",
    )
    assert res.archive_dir.resolve().is_relative_to(tmp_path.resolve())
    assert ".." not in res.archive_dir.relative_to(tmp_path).as_posix()
    nul = run(tmp_path, company="NUL")
    assert nul.archive_dir.parent.name == "NUL_"


def test_umlauts_survive_in_names(tmp_path: Path) -> None:
    assert person_part("Jörg Müller-Lüdenscheidt") == "Jörg_Müller-Lüdenscheidt"
    assert archive_dir(tmp_path, "Größe AG", "Leiter", "Kz-1").parent.name == "Größe-AG"


@given(st.text(), st.text(), st.text())
def test_any_company_role_and_id_stay_inside(company: str, role: str, job_id: str) -> None:
    base = Path("out").resolve()
    folder = archive_dir(base, company, role, job_id)
    assert folder.is_relative_to(base) and folder.parent.parent == base
