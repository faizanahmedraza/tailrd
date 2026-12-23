import json
import shutil
import socket
from datetime import date, datetime
from pathlib import Path

import pytest
from PIL import Image

from tailrd.config import Settings
from tailrd.errors import VerificationError
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.documents import ApplicationOptions
from tailrd.output.writer import letter_needs_edit
from tailrd.pipeline import (
    assets_for,
    cv_layout_for,
    default_options,
    languages_of,
    rewrite_letters,
    run_application,
)
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.render.engine import TemplateRegistry
from tailrd.render.pdf import analyse_pdf
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent
CLOCK = datetime(2026, 11, 7, 14, 5, 9, 123456)
REGISTRY = TemplateRegistry()


def settings_for(tmp: Path) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"),
        TAILRD_OUTPUT_DIR=str(tmp / "out"),
    )


def save_profile(settings: Settings, cv_file: str, *, with_assets: bool = True):  # type: ignore[no-untyped-def]
    store = ProfileStore(settings.profile_dir)
    profile = parse_with_rules((ROOT / "tests/fixtures" / cv_file).read_text(encoding="utf-8"))
    if with_assets:
        store.assets_dir.mkdir(parents=True)
        Image.new("RGB", (300, 400), (150, 160, 170)).save(
            store.assets_dir / "photo.jpg", quality=85
        )
        Image.new("RGBA", (450, 150), (0, 0, 0, 0)).save(store.assets_dir / "signature.png")
        profile = set_value(profile, "personal.photo_file", "photo.jpg")
        profile = set_value(profile, "personal.signature_file", "signature.png")
    store.save(profile)
    return profile, store


def jd(name: str):  # type: ignore[no-untyped-def]
    return extract_jd((ROOT / "samples" / name).read_text(encoding="utf-8"), None).jd


def options(**kw) -> ApplicationOptions:  # type: ignore[no-untyped-def]
    base = {
        "language": "en", "layout": "international_en", "include_photo": False, "include_signature": False,
        "place": "Munich", "date": date(2026, 11, 7), "export_docx": False,
    }  # fmt: skip
    return ApplicationOptions(**{**base, **kw})


CV_REPLY = {
    "summary": "Data analyst with 4 years of experience in retail analytics.", "summary_sources": ["summary"],
    "experience": [
        {"id": "exp-1", "relevance": 0.9, "bullets": [{"text": "Built weekly Power BI sales dashboards for 12 store managers.", "source_ids": ["exp-1.b1"]}]},
        {"id": "exp-2", "relevance": 0.4, "bullets": [{"text": "Maintained Excel and SQL reports on delivery performance.", "source_ids": ["exp-2.b1"]}]},
    ],
    "education": [{"id": "edu-1"}], "projects": [], "skills": ["Power BI", "SQL", "Python"], "certifications": ["cert-1"],
}  # fmt: skip
LETTER = [
    "Northwind Analytics helps retailers understand what their customers buy and why, and the Senior Data Analyst role puts that work in front of grocery clients. That is close to what I have done for the last four years in retail analytics at BrightMart Ltd, where I turn sales data into reports that store managers actually use. I would like to bring that experience to your team in London.",
    "At BrightMart I built weekly sales dashboards in Power BI that 12 store managers use every week. The work started with a mess. Three source systems, one for the tills, one for customer records and one for inventory, did not agree with each other. I combined them into a single reporting model, so the dashboards finally showed one version of the numbers. Your posting asks for strong SQL and Power BI skills, and this project used both every day.",
    "Reports took too long to produce, so I automated them. Using SQL and Python scripts, I cut report preparation from 6 hours to 1 hour. The time that came back went into answering follow-up questions from the stores instead of rebuilding the same tables. Before BrightMart, at Northfield Logistics, I maintained delivery performance reports in Excel and SQL and prepared data in Python with pandas for the forecasting team. That taught me to explain a number before anyone asks about it, and at Northwind I would use the same habit to coach junior analysts and keep client reporting reliable.",
    "I would be glad to talk about how this fits your grocery clients and which questions you want your next reports to answer.",
]
SOURCES = [
    ["summary", "exp-1", "exp-2"],
    ["exp-1.b1", "exp-1.b2", "exp-1.b3"],
    ["exp-1.b2", "exp-2.b1", "exp-2.b2"],
    [],
]


def fake_llm() -> FakeLlmClient:
    def handler(req: LlmRequest) -> str:
        if "tailor a candidate's CV" in req.system:
            return json.dumps(CV_REPLY)
        return json.dumps(
            {"paragraphs": [{"text": t, "source_ids": SOURCES[i]} for i, t in enumerate(LETTER)]}
        )

    return FakeLlmClient(handler)


def names(paths: list[Path]) -> list[str]:
    return sorted(p.name for p in paths)


def test_english_run_with_ai_writes_both_documents_and_archive(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    llm = fake_llm()
    events: list[str] = []
    res = run_application(
        s, profile, jd("jd_en.txt"), options(), llm, now=lambda: CLOCK, on_progress=events.append
    )
    role = "Senior-Data-Analyst-Retail-Insights"
    assert names(res.files.archive) == sorted(
        [
            f"Alex_Morgan_CV_{role}.pdf",
            f"Alex_Morgan_CoverLetter_{role}.pdf",
            "analysis.md",
            "jd.txt",
        ]
    )
    assert names(res.files.upload_ready) == ["CV_Alex_Morgan.pdf", "CoverLetter_Alex_Morgan.pdf"]
    assert events == [
        "Writing CV",
        "Rendering CV",
        "Writing cover letter",
        "Rendering cover letter",
        "Analysing the fit",
        "Saving files",
    ]
    assert res.warnings == []

    cv = analyse_pdf((s.output_dir / "Northwind-Analytics-Ltd" / "CV_Alex_Morgan.pdf").read_bytes())
    assert cv.pages == 1 and cv.images == 0 and cv.all_fonts_embedded
    assert (
        "Alex Morgan" in cv.text
        and "Mar 2022 – Present" in cv.text
        and "Built weekly Power BI sales dashboards" in cv.text
    )
    letter = analyse_pdf(
        (s.output_dir / "Northwind-Analytics-Ltd" / "CoverLetter_Alex_Morgan.pdf").read_bytes()
    )
    assert (
        letter.pages == 1
        and "Munich, 7 November 2026" in letter.text
        and "Dear Priya Nair," in letter.text
    )
    assert (
        "Application for Senior Data Analyst - Retail Insights (Ref. NA-2026-0417)" in letter.text
        and "Kind regards" in letter.text
    )

    report = (res.files.archive_dir / "analysis.md").read_text(encoding="utf-8")
    for heading in (
        "## Summary",
        "## Apply recommendation",
        "## ATS score",
        "## Interview chance",
        "## Next steps",
        "## Interview preparation",
        "### Gaps to address honestly",
        "## How the documents were made",
    ):
        assert heading in report, heading
    assert (
        "- [ ] Apply for Senior Data Analyst - Retail Insights at Northwind Analytics Ltd."
        in report
    )
    assert "Never sent: photo, signature, name" in report and "an estimate" in report.lower()
    assert (
        res.analyses["en"].recommendation in ("Strong Yes", "Yes", "Maybe", "No")
        and 3 <= len(res.analyses["en"].reasons) <= 5
    )
    assert res.analyses["en"].ats.score == sum(res.analyses["en"].ats.breakdown.values())

    entry = TrackerRepo(s.data_dir / "tailrd.db").list_all()[0]
    assert (entry.company, entry.status, entry.job_id) == (
        "Northwind Analytics Ltd",
        "draft",
        "NA-2026-0417",
    )
    assert entry.run_dir == str(res.files.archive_dir)


def long_summary_profile(s: Settings):  # type: ignore[no-untyped-def]
    """A profile whose CV cannot fit on one page, however it is shrunk or trimmed."""
    profile, _ = save_profile(s, "cv_en.txt")
    huge = json.dumps([{"text": "Reliable analyst who delivers. " * 120}] * 4)
    for exp in profile.experience:
        profile = set_value(profile, f"experience[{exp.id}].bullets", huge)
    return profile


def test_cv_may_run_longer_unless_one_page_is_asked(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile = long_summary_profile(s)
    res = run_application(s, profile, jd("jd_en.txt"), options(), None, now=lambda: CLOCK)
    cv = analyse_pdf((s.output_dir / "Northwind-Analytics-Ltd" / "CV_Alex_Morgan.pdf").read_bytes())
    assert cv.pages > 1 and not any("removed" in w for w in res.warnings)


def test_one_page_cv_that_cannot_fit_stops_with_a_profile_hint(tmp_path: Path) -> None:
    from tailrd.errors import LayoutFitError

    s = settings_for(tmp_path)
    profile = long_summary_profile(s)
    with pytest.raises(LayoutFitError, match="profile") as err:
        run_application(
            s, profile, jd("jd_en.txt"), options(cv_one_page=True), None, now=lambda: CLOCK
        )
    assert "one page" in err.value.user_message
    assert not list(s.output_dir.glob("*.pdf"))


def test_chosen_font_size_is_used_and_a_one_page_cv_may_still_shrink(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    res = run_application(
        s, profile, jd("jd_en.txt"), options(font_size_pt=11.5), None, now=lambda: CLOCK
    )
    assert res.runs[0].cv_fit.font_pt == 11.5 and res.runs[0].letter_fit.font_pt <= 11.5
    tight = run_application(
        s, profile, jd("jd_en.txt"), options(font_size_pt=12, cv_one_page=True), None,
        now=lambda: datetime(2026, 11, 8, 9, 0, 0),
    )  # fmt: skip
    assert (
        analyse_pdf(
            (s.output_dir / "Northwind-Analytics-Ltd" / "CV_Alex_Morgan.pdf").read_bytes()
        ).pages
        == 1
    )
    assert tight.runs[0].cv_fit.font_pt <= 12


def test_the_same_job_is_one_application_whatever_its_status(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    job = jd("jd_en.txt")
    repo = TrackerRepo(s.data_dir / "tailrd.db")
    first = run_application(s, profile, job, options(), None, now=lambda: CLOCK)
    assert not first.application_updated and first.application.id is not None
    repo.set_status(first.application.id, "interview", date(2026, 11, 8), "call on Friday")
    later = datetime(2026, 11, 9, 8, 0, 0)
    second = run_application(s, profile, job, options(), None, now=lambda: later)
    assert second.application_updated and second.application.id == first.application.id
    [only] = repo.list_all()
    assert only.status == "interview" and only.notes == "call on Friday"
    assert only.run_dir == str(second.files.archive_dir) == str(first.files.archive_dir)
    # the same reference at the same company is the same job even when the text was edited
    edited = job.model_copy(update={"raw_text": job.raw_text + "\nNew paragraph."})
    third = run_application(
        s, profile, edited, options(), None, now=lambda: datetime(2026, 11, 10, 8, 0, 0)
    )
    assert third.application_updated and len(repo.list_all()) == 1
    other = job.model_copy(update={"job_id": "OTHER-1", "raw_text": "A different posting."})
    run_application(s, profile, other, options(), None, now=lambda: datetime(2026, 11, 11, 8, 0, 0))
    assert len(repo.list_all()) == 2


def test_another_role_at_the_same_company_is_its_own_application(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    job = jd("jd_en.txt")
    repo = TrackerRepo(s.data_dir / "tailrd.db")
    first = run_application(s, profile, job, options(), None, now=lambda: CLOCK)
    # same company, same reference, same text, other role: not the same application
    other = job.model_copy(update={"role_title": "Platform Engineer (m/w/d)"})
    second = run_application(
        s, profile, other, options(), None, now=lambda: datetime(2026, 11, 7, 15, 0, 0)
    )
    assert not second.application_updated and second.application.id != first.application.id
    assert {a.role for a in repo.list_all()} == {job.role_title, "Platform Engineer (m/w/d)"}
    assert first.files.archive_dir != second.files.archive_dir
    assert "Platform-Engineer" in second.files.archive_dir.name
    assert any("Platform-Engineer" in p.name for p in second.files.archive)
    # the same role again, even written differently, is still the same application
    again = other.model_copy(update={"role_title": "platform engineer"})
    third = run_application(
        s, profile, again, options(), None, now=lambda: datetime(2026, 11, 8, 9, 0, 0)
    )
    assert third.application_updated and third.application.id == second.application.id


def test_output_folder_is_copied_in_full_when_a_copy_folder_is_set(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    dest = tmp_path / "copy"
    # Seed an existing local file in output/ to verify it syncs over and local output/ is cleaned.
    old_local = s.output_dir / "Earlier-Co" / "Role"
    old_local.mkdir(parents=True)
    (old_local / "CV.pdf").write_bytes(b"%PDF earlier")

    s.link_dir = str(dest)
    profile, _ = save_profile(s, "cv_en.txt")
    res = run_application(s, profile, jd("jd_en.txt"), options(), None, now=lambda: CLOCK)
    assert res.link is not None and res.link.is_dir() and not res.link.is_symlink()
    assert res.link == res.files.archive_dir
    assert res.files.archive_dir.is_relative_to(dest)
    # Earlier local output was synced over, new output written straight to dest, local output cleaned.
    assert (dest / "Earlier-Co" / "Role" / "CV.pdf").read_bytes() == b"%PDF earlier"
    assert not any(p.is_file() for p in s.output_dir.rglob("*"))


def test_requests_sent_to_the_model_contain_no_personal_data(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    profile = set_value(profile, "personal.nationality", "Liechtensteinerin")
    llm = fake_llm()
    run_application(s, profile, jd("jd_en.txt"), options(), llm, now=lambda: CLOCK)
    assert len(llm.requests) >= 2
    for req in llm.requests:
        text = req.system + req.user
        for secret in (
            "Alex Morgan",
            "alex.morgan@example.com",
            "7700",
            "Liechtensteinerin",
            "photo.jpg",
            "signature.png",
        ):
            assert secret not in text


def test_german_run_with_photo_and_signature(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, store = save_profile(s, "cv_de.txt")
    assets = assets_for(profile, store)
    opts = default_options(profile, jd("jd_de.txt"), REGISTRY, assets, date(2026, 11, 7))
    assert opts.layout == "lebenslauf_de" and opts.language == "de"
    assert opts.include_photo is False  # the job asks for no photo
    opts = opts.model_copy(update={"include_photo": True, "include_signature": True})
    res = run_application(s, profile, jd("jd_de.txt"), opts, None, now=lambda: CLOCK)
    cv = analyse_pdf(
        (s.output_dir / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()
    )
    assert cv.pages == 1 and cv.images == 2 and cv.all_fonts_embedded
    for text in (
        "Berufserfahrung",
        "Ausbildung",
        "03/2021 – heute",
        "München, 07.11.2026",
        "Rheinwerk Logistik GmbH",
    ):
        assert text in cv.text, text
    letter = analyse_pdf(
        (s.output_dir / "Isarwerk-Software-GmbH" / "CoverLetter_Lena_Schneider.pdf").read_bytes()
    )
    assert (
        letter.images == 1
        and "Sehr geehrte Frau Brandt," in letter.text
        and "Mit freundlichen Grüßen" in letter.text
    )
    assert any("No AI model" in w for w in res.warnings)


def test_both_languages_use_matching_layouts_and_suffix_every_file(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_de.txt", with_assets=False)
    res = run_application(
        s,
        profile,
        jd("jd_de.txt"),
        options(language="both", layout="lebenslauf_de", place="München"),
        None,
        now=lambda: CLOCK,
    )
    assert [(r.lang, r.cv_layout, r.letter_layout) for r in res.runs] == [
        ("de", "lebenslauf_de", "din5008_de"), ("en", "international_en", "standard_en"),
    ]  # fmt: skip
    assert names(res.files.upload_ready) == ["CV_Lena_Schneider_DE.pdf", "CV_Lena_Schneider_EN.pdf"]
    assert names(res.files.needs_edit) == [  # no AI: plain template letters
        "CoverLetter_Lena_Schneider_DE.pdf", "CoverLetter_Lena_Schneider_EN.pdf",
    ]  # fmt: skip
    archive = names(res.files.archive)
    assert (
        "analysis_DE.md" in archive
        and "analysis_EN.md" in archive
        and sum(n.endswith("_EN.pdf") for n in archive) == 2
    )
    de = analyse_pdf(
        (s.output_dir / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider_DE.pdf").read_bytes()
    ).text
    en = analyse_pdf(
        (s.output_dir / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider_EN.pdf").read_bytes()
    ).text
    assert (
        "Berufserfahrung" in de
        and "Experience" not in de
        and "Experience" in en
        and "Berufserfahrung" not in en
    )
    assert "03/2021" in de and "Mar 2021" in en and "Mar 2021" not in de and "03/2021" not in en


def test_ats_safe_never_contains_images_even_if_requested(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    res = run_application(
        s,
        profile,
        jd("jd_en.txt"),
        options(layout="ats_safe", include_photo=True, include_signature=True),
        None,
        now=lambda: CLOCK,
    )
    assert (
        analyse_pdf(
            (s.output_dir / "Northwind-Analytics-Ltd" / "CV_Alex_Morgan.pdf").read_bytes()
        ).images
        == 0
    )
    assert res.runs[0].cv_layout == "ats_safe"


def test_rerun_with_the_same_clock_is_idempotent(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt", with_assets=False)
    first = run_application(s, profile, jd("jd_en.txt"), options(), None, now=lambda: CLOCK)
    files_before = sorted(
        p.relative_to(s.output_dir).as_posix() for p in s.output_dir.rglob("*") if p.is_file()
    )
    second = run_application(s, profile, jd("jd_en.txt"), options(), None, now=lambda: CLOCK)
    files_after = sorted(
        p.relative_to(s.output_dir).as_posix() for p in s.output_dir.rglob("*") if p.is_file()
    )
    assert files_before == files_after and first.files.archive_dir == second.files.archive_dir


def test_missing_photo_is_reported_not_fatal(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_de.txt", with_assets=False)
    res = run_application(
        s,
        profile,
        jd("jd_de.txt"),
        options(language="de", layout="lebenslauf_de", include_photo=True, place="München"),
        None,
        now=lambda: CLOCK,
    )
    assert any("No photo is stored" in w for w in res.warnings)
    assert (
        analyse_pdf(
            (s.output_dir / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()
        ).images
        == 0
    )


def test_defaults_follow_layout_language_and_assets(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, store = save_profile(s, "cv_en.txt")
    assets = assets_for(profile, store)
    en = default_options(profile, jd("jd_en.txt"), REGISTRY, assets, date(2026, 11, 7))
    assert (en.language, en.layout, en.include_photo, en.include_signature) == (
        "en",
        "international_en",
        False,
        False,
    )
    assert en.place == "London"
    modern = set_value(profile, "preferences.preferred_layout", "modern_two_column")
    picked = default_options(modern, jd("jd_en.txt"), REGISTRY, assets, date(2026, 11, 7))
    assert picked.layout == "modern_two_column"  # a preferred layout also works in English
    plain = default_options(
        profile,
        jd("jd_en.txt"),
        REGISTRY,
        assets_for(profile.model_copy(update={}), ProfileStore(tmp_path / "none")),
        date(2026, 11, 7),
    )
    assert plain.include_photo is False


def test_layout_and_language_helpers(tmp_path: Path) -> None:
    assert languages_of("both") == ["de", "en"] and languages_of("de") == ["de"]
    assert cv_layout_for(REGISTRY, "ats_safe", "de").manifest.id == "ats_safe"
    assert cv_layout_for(REGISTRY, "modern_two_column", "en").manifest.id == "modern_two_column"
    # The standard pair follows the language, so a bilingual run gets Lebenslauf + International.
    assert cv_layout_for(REGISTRY, "lebenslauf_de", "en").manifest.id == "international_en"
    assert cv_layout_for(REGISTRY, "international_en", "de").manifest.id == "lebenslauf_de"
    german_only = tmp_path / "templates"
    shutil.copytree(REGISTRY.root, german_only)
    manifest = german_only / "cv" / "lebenslauf_de" / "manifest.json"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('["de", "en"]', '["de"]'), encoding="utf-8"
    )
    assert (
        cv_layout_for(TemplateRegistry(german_only), "lebenslauf_de", "en").manifest.id
        == "international_en"
    )


def _docx_text(path: Path) -> str:
    from docx import Document
    from docx.oxml.ns import qn

    body = Document(str(path)).element.body
    lines = ("".join(t.text or "" for t in p.iter(qn("w:t"))) for p in body.iter(qn("w:p")))
    return " ".join(" ".join(lines).split())


def _docx_parts(path: Path) -> list[str]:
    import zipfile

    with zipfile.ZipFile(path) as z:
        return z.namelist()


def test_docx_export_keeps_headings_dates_language_and_pictures(tmp_path: Path) -> None:
    from docx import Document

    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_de.txt")
    profile = set_value(profile, "personal.birth_date", "1990-01-31")
    res = run_application(
        s, profile, jd("jd_de.txt"), options(language="both", layout="lebenslauf_de", include_photo=True,
        include_signature=True, place="München", include_personal={"birth_date"}, export_docx=True,
        attachments=["Zeugnisse"]), None, now=lambda: CLOCK,
    )  # fmt: skip
    out = s.output_dir
    assert {p.name for p in (out / "Isarwerk-Software-GmbH").glob("*.docx")} == {
        "CV_Lena_Schneider_DE.docx", "CV_Lena_Schneider_EN.docx",
        "CoverLetter_Lena_Schneider_DE.docx", "CoverLetter_Lena_Schneider_EN.docx",
    }  # fmt: skip
    assert not list(res.files.archive_dir.glob("*.docx"))

    de_path = out / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider_DE.docx"
    de = Document(str(de_path))
    headings = [p.text for p in de.paragraphs if p.style.name.startswith("Heading")]
    assert _docx_text(de_path).startswith("Lena Schneider")  # the name sits beside the photo
    assert {"Persönliche Daten", "Berufserfahrung", "Ausbildung", "Kenntnisse"} <= set(headings)
    text = _docx_text(de_path)
    assert "Geburtsdatum: 31.01.1990" in text and "03/2021" in text and "heute" in text.lower()
    assert de.element.body.xpath('.//w:pStyle[@w:val="ListBullet"]')  # real bullets, in the grid
    assert de.tables  # the date column of the layout
    parts = _docx_parts(de_path)
    assert len([n for n in parts if n.startswith("word/media/")]) == 2  # photo and signature
    assert "word/fonts/font1.odttf" in parts  # the PDF's font travels with the file

    en_path = out / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider_EN.docx"
    assert "Experience" in [
        p.text for p in Document(str(en_path)).paragraphs if p.style.name.startswith("Heading")
    ]
    assert "Mar 2021" in _docx_text(en_path)

    letter_path = out / "Isarwerk-Software-GmbH" / "CoverLetter_Lena_Schneider_DE.docx"
    letter = _docx_text(letter_path)
    assert "Anlagen: Zeugnisse" in letter and "Isarwerk Software GmbH" in letter
    assert "Sehr geehrte Frau Brandt" in letter and "München, " in letter
    letter_parts = _docx_parts(letter_path)
    assert len([n for n in letter_parts if n.startswith("word/media/")]) == 1  # the signature
    assert "word/header1.xml" in letter_parts  # DIN 5008 fold marks


@pytest.mark.parametrize("layout", [m.id for m in REGISTRY.list("cv") if "de" in m.languages])
def test_every_layout_gets_a_word_file_with_the_same_pictures(tmp_path: Path, layout: str) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_de.txt")
    run_application(
        s, profile, jd("jd_de.txt"),
        options(language="de", layout=layout, include_photo=True, include_signature=True,
                place="München", export_docx=True), None, now=lambda: CLOCK,
    )  # fmt: skip
    path = s.output_dir / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.docx"
    pdf = analyse_pdf(
        (s.output_dir / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()
    )
    media = [n for n in _docx_parts(path) if n.startswith("word/media/")]
    assert pdf.images == (0 if layout == "ats_safe" else 2)  # ATS-Safe drops pictures
    assert len(media) == pdf.images
    text = _docx_text(path)
    for word in ("Lena Schneider", "Berufserfahrung", "Kenntnisse", "Note: 1,9"):
        assert word in text, word


def test_docx_is_on_by_default_and_can_be_switched_off(tmp_path: Path) -> None:
    assert ApplicationOptions.model_fields["export_docx"].default is True
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    run_application(s, profile, jd("jd_en.txt"), options(), None, now=lambda: CLOCK)
    assert not list(s.output_dir.rglob("*.docx"))


def _block_internet(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    attempts: list[object] = []
    real_connect = socket.socket.connect

    def guarded(self: socket.socket, address: object) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            attempts.append(address)
            raise OSError("no internet in this test")
        real_connect(self, address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", guarded)
    return attempts


def test_full_run_with_ollama_needs_no_internet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from tailrd.llm.ollama import OllamaClient

    def ollama(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1" and request.url.path == "/api/chat"
        system = json.loads(request.content)["messages"][0]["content"]
        reply = (
            CV_REPLY
            if "tailor a candidate's CV" in system
            else {
                "paragraphs": [{"text": t, "source_ids": SOURCES[i]} for i, t in enumerate(LETTER)]
            }
        )
        return httpx.Response(200, json={"message": {"content": json.dumps(reply)}})

    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    attempts = _block_internet(monkeypatch)
    client = OllamaClient(
        extract_model="m", write_model="m", http=httpx.Client(transport=httpx.MockTransport(ollama))
    )
    assert client.is_local
    res = run_application(s, profile, jd("jd_en.txt"), options(), client, now=lambda: CLOCK)
    assert attempts == [] and res.warnings == []
    assert (s.output_dir / "Northwind-Analytics-Ltd" / "CV_Alex_Morgan.pdf").is_file()
    assert res.runs[0].letter.source == "llm" and res.runs[0].cv.source == "llm"


def test_letter_layout_choice_and_fallback(tmp_path: Path) -> None:
    from tailrd.pipeline import letter_layout_for

    assert letter_layout_for(REGISTRY, "en").manifest.id == "standard_en"
    assert letter_layout_for(REGISTRY, "de").manifest.id == "din5008_de"
    assert letter_layout_for(REGISTRY, "en", "modern_letter").manifest.id == "modern_letter"
    assert letter_layout_for(REGISTRY, "de", "minimal_letter").manifest.id == "minimal_letter"
    assert (
        letter_layout_for(REGISTRY, "en", "din5008_de").manifest.id == "standard_en"
    )  # German only
    assert letter_layout_for(REGISTRY, "de", "standard_en").manifest.id == "din5008_de"
    assert letter_layout_for(REGISTRY, "en", "nope").manifest.id == "standard_en"


def test_run_uses_the_chosen_letter_layout_per_language(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_de.txt")
    res = run_application(
        s, profile, jd("jd_de.txt"), options(language="both", layout="lebenslauf_de", letter_layout="din5008_de"),
        None, now=lambda: CLOCK,
    )  # fmt: skip
    assert [r.letter_layout for r in res.runs] == ["din5008_de", "standard_en"]  # EN falls back
    res = run_application(
        s, profile, jd("jd_de.txt"), options(language="both", layout="lebenslauf_de", letter_layout="modern_letter"),
        None, now=lambda: CLOCK,
    )  # fmt: skip
    assert [r.letter_layout for r in res.runs] == ["modern_letter", "modern_letter"]
    for name in ("CoverLetter_Lena_Schneider_DE.pdf", "CoverLetter_Lena_Schneider_EN.pdf"):
        report = analyse_pdf((s.output_dir / "Isarwerk-Software-GmbH" / name).read_bytes())
        assert report.pages == 1 and "Lena Schneider" in report.text


def test_a_cv_only_run_writes_no_cover_letter(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    events: list[str] = []
    res = run_application(
        s, profile, jd("jd_en.txt"), options(include_letter=False, export_docx=True), llm := fake_llm(),
        now=lambda: CLOCK, on_progress=events.append,
    )  # fmt: skip
    assert names(res.files.upload_ready) == ["CV_Alex_Morgan.docx", "CV_Alex_Morgan.pdf"]
    assert not [n for n in names(res.files.archive) if n.startswith("CoverLetter")]
    assert res.runs[0].letter is None and res.runs[0].letter_fit is None
    assert "Writing cover letter" not in events and "Writing CV" in events
    assert llm.requests and all("tailor a candidate's CV" in r.system for r in llm.requests)
    assert res.analyses  # the fit report is still made


def test_only_the_letter_is_written_again(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    job = jd("jd_en.txt")
    first = run_application(s, profile, job, options(), None, now=lambda: CLOCK)
    folder, company = first.files.archive_dir, first.files.archive_dir.parent
    letter = next(p for p in folder.glob("*CoverLetter*.pdf"))
    assert names(first.files.needs_edit) == ["CoverLetter_Alex_Morgan.pdf"]
    assert letter_needs_edit(folder, letter.stem)
    other_files = {p: p.read_bytes() for p in folder.iterdir() if "etter" not in p.name}
    template = letter.read_bytes()

    def broken(_req: LlmRequest) -> str:
        text = "Northwind Analytics: I led 900 people as Senior Data Analyst."
        return json.dumps({"paragraphs": [{"text": text, "source_ids": []}]})

    with pytest.raises(VerificationError, match="not changed"):
        rewrite_letters(s, profile, job, options(), FakeLlmClient(broken), first.application)
    assert letter.read_bytes() == template and letter_needs_edit(folder, letter.stem)

    llm = fake_llm()
    done = rewrite_letters(s, profile, job, options(), llm, first.application)
    assert llm.requests and not any("tailor a candidate's CV" in r.system for r in llm.requests)
    assert done.files.upload_ready == [company / "CoverLetter_Alex_Morgan.pdf"]
    assert done.files.needs_edit == [] and not letter_needs_edit(folder, letter.stem)
    assert "BrightMart" in analyse_pdf(letter.read_bytes()).text and letter.read_bytes() != template
    assert {p: p.read_bytes() for p in other_files} == other_files
    tracked = TrackerRepo(s.data_dir / "tailrd.db").list_all()
    assert tracked == [first.application]

    # Another role ran there last: its CV stays paired with its own letter.
    other = job.model_copy(update={"role_title": "Platform Engineer"})
    run_application(s, profile, other, options(), fake_llm(), now=lambda: CLOCK)
    before = (company / "CoverLetter_Alex_Morgan.pdf").read_bytes()
    again = rewrite_letters(s, profile, job, options(), fake_llm(), first.application)
    assert again.files.upload_ready == [letter]
    assert (company / "CoverLetter_Alex_Morgan.pdf").read_bytes() == before


def test_root_copies_live_in_the_company_folder_not_the_output_folder(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    res = run_application(
        s, profile, jd("jd_en.txt"), options(export_docx=True), None, now=lambda: CLOCK
    )
    company = res.files.archive_dir.parent
    assert company.parent == s.output_dir
    assert sorted(p.name for p in company.glob("*.*")) == [
        "CV_Alex_Morgan.docx", "CV_Alex_Morgan.pdf",
        "CoverLetter_Alex_Morgan.docx", "CoverLetter_Alex_Morgan.pdf",
    ]  # fmt: skip
    assert not [p for p in s.output_dir.iterdir() if p.is_file()]


def test_make_options_resolves_the_letter_layout(tmp_path: Path) -> None:
    from tailrd.apply import make_options
    from tailrd.render.context import Assets

    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt", with_assets=False)
    base = make_options(profile, jd("jd_en.txt"), REGISTRY, Assets(), date(2026, 11, 7))
    assert base.letter_layout == "standard_en"
    chosen = make_options(
        profile,
        jd("jd_en.txt"),
        REGISTRY,
        Assets(),
        date(2026, 11, 7),
        letter_layout="minimal_letter",
    )
    assert chosen.letter_layout == "minimal_letter"
    odd = make_options(
        profile, jd("jd_en.txt"), REGISTRY, Assets(), date(2026, 11, 7), letter_layout="x"
    )
    assert odd.letter_layout == "standard_en"


def test_photo_and_signature_work_on_an_english_cv_and_letter(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    profile, _ = save_profile(s, "cv_en.txt")
    run_application(
        s, profile, jd("jd_en.txt"),
        options(include_photo=True, include_signature=True, letter_signature=True),
        None, now=lambda: CLOCK,
    )  # fmt: skip
    cv = analyse_pdf((s.output_dir / "Northwind-Analytics-Ltd" / "CV_Alex_Morgan.pdf").read_bytes())
    letter = analyse_pdf(
        (s.output_dir / "Northwind-Analytics-Ltd" / "CoverLetter_Alex_Morgan.pdf").read_bytes()
    )
    assert (
        cv.images == 2 and letter.images == 1
    )  # photo and signature on the CV, signature on the letter
