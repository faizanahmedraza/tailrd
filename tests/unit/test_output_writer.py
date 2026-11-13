from datetime import datetime
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from tailrd.output.writer import DocFile, archive_dir, person_part, write_outputs

MOMENT = datetime(2026, 11, 7, 14, 5, 9)


def run(
    out: Path,
    langs: tuple[str, ...] = ("en",),
    company: str = "Isarwerk Software GmbH",
    pdf: bytes = b"%PDF-1",
):  # type: ignore[no-untyped-def]
    docs = [DocFile(kind, lang, pdf + lang.encode()) for lang in langs for kind in ("cv", "letter")]  # type: ignore[arg-type]
    return write_outputs(
        out, company=company, job_id="IW-2026-118", full_name="Lena Schneider", moment=MOMENT,
        docs=docs, analyses={lang: f"# Analysis {lang}" for lang in langs}, jd_text="job text",  # type: ignore[misc]
    )  # fmt: skip


def names(paths: list[Path]) -> list[str]:
    return sorted(p.name for p in paths)


def test_single_language_layout(tmp_path: Path) -> None:
    res = run(tmp_path)
    tag = "Isarwerk-Software-GmbH_IW-2026-118_20261107-140509"
    assert res.archive_dir == tmp_path / "Isarwerk-Software-GmbH" / "IW-2026-118_20261107-140509"
    assert names(res.archive) == sorted(
        [f"CV_{tag}.pdf", f"CoverLetter_{tag}.pdf", "analysis.md", "jd.txt"]
    )
    assert names(res.upload_ready) == ["CV_Lena_Schneider.pdf", "CoverLetter_Lena_Schneider.pdf"]
    assert all(p.parent == tmp_path for p in res.upload_ready)
    assert (res.archive_dir / "jd.txt").read_text(encoding="utf-8") == "job text"


def test_both_languages_suffix_every_document_in_both_places(tmp_path: Path) -> None:
    res = run(tmp_path, ("de", "en"))
    assert names(res.upload_ready) == [
        "CV_Lena_Schneider_DE.pdf", "CV_Lena_Schneider_EN.pdf",
        "CoverLetter_Lena_Schneider_DE.pdf", "CoverLetter_Lena_Schneider_EN.pdf",
    ]  # fmt: skip
    archived = names(res.archive)
    assert (
        sum(n.endswith("_DE.pdf") for n in archived) == 2
        and sum(n.endswith("_EN.pdf") for n in archived) == 2
    )
    assert "analysis_DE.md" in archived and "analysis_EN.md" in archived and "jd.txt" in archived


def test_rerun_with_same_moment_is_idempotent_and_overwrites_upload_copies(tmp_path: Path) -> None:
    first = run(tmp_path, pdf=b"%PDF-old")
    before = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    second = run(tmp_path, pdf=b"%PDF-new")
    after = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert before == after and first.archive == second.archive
    assert second.upload_ready[0].read_bytes().startswith(b"%PDF-new")
    assert not [p for p in tmp_path.rglob("*.tmp")]


def test_new_run_gets_a_new_archive_folder_but_same_upload_names(tmp_path: Path) -> None:
    run(tmp_path)
    later = datetime(2026, 11, 8, 9, 0, 0)
    docs = [DocFile("cv", "en", b"%PDF-2")]
    res = write_outputs(tmp_path, company="Isarwerk Software GmbH", job_id="IW-2026-118", full_name="Lena Schneider",
                        moment=later, docs=docs, analyses={"en": "x"}, jd_text="t")  # fmt: skip
    assert res.archive_dir.name == "IW-2026-118_20261108-090000"
    assert len(list((tmp_path / "Isarwerk-Software-GmbH").iterdir())) == 2
    assert (tmp_path / "CV_Lena_Schneider.pdf").read_bytes() == b"%PDF-2"


def test_hostile_names_stay_inside_output(tmp_path: Path) -> None:
    res = run(
        tmp_path,
        company="../../Windows/System32",
    )
    assert res.archive_dir.resolve().is_relative_to(tmp_path.resolve())
    assert ".." not in res.archive_dir.relative_to(tmp_path).as_posix()
    nul = run(tmp_path, company="NUL")
    assert nul.archive_dir.parent.name == "NUL_"


def test_the_role_is_part_of_the_folder_and_file_names(tmp_path: Path) -> None:
    res = write_outputs(
        tmp_path, company="Isarwerk Software GmbH", job_id="IW-2026-118",
        full_name="Lena Schneider", moment=MOMENT, docs=[DocFile("cv", "en", b"%PDF-1")],
        analyses={"en": "x"}, jd_text="t", role="Data Engineer (m/w/d)",
    )  # fmt: skip
    assert res.archive_dir.name == "Data-Engineer_IW-2026-118_20261107-140509"
    assert "CV_Isarwerk-Software-GmbH_Data-Engineer_IW-2026-118_20261107-140509.pdf" in names(
        res.archive
    )
    other = archive_dir(tmp_path, "Isarwerk Software GmbH", "IW-2026-118", MOMENT, "Backend Dev")
    assert other != res.archive_dir


def test_umlauts_survive_in_names(tmp_path: Path) -> None:
    assert person_part("Jörg Müller-Lüdenscheidt") == "Jörg_Müller-Lüdenscheidt"
    assert archive_dir(tmp_path, "Größe AG", "Kz-1", MOMENT).parent.name == "Größe-AG"


@given(st.text(), st.text())
def test_any_company_and_id_stay_inside(company: str, job_id: str) -> None:
    base = Path("out").resolve()
    folder = archive_dir(base, company, job_id, MOMENT)
    assert folder.is_relative_to(base) and folder.parent.parent == base
