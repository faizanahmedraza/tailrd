from datetime import date
from pathlib import Path

import pytest

from tailrd.generate.fitter import fit_pages
from tailrd.generate.humanizer import MAX_WORDS, words
from tailrd.jd.extractor import extract_jd
from tailrd.lang.closings import CLOSING, salutation, subject_line
from tailrd.models.documents import ApplicationOptions, LetterContent
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, letter_context
from tailrd.render.engine import TemplateRegistry, render_html
from tailrd.render.pdf import analyse_pdf

ROOT = Path(__file__).parent.parent.parent
REGISTRY = TemplateRegistry()
SENTENCE = (
    "Ich habe in den letzten Jahren Schnittstellen für die Sendungsverfolgung entwickelt und dabei gelernt, "
    "wie man Abfragen schnell und Tests verlässlich macht. "
)
SENTENCE_EN = (
    "Over the last years I built reports for store managers and learned how to make queries fast and "
    "numbers easy to trust. "
)


@pytest.fixture(scope="module")
def renderer():  # type: ignore[no-untyped-def]
    with ChromiumRenderer() as r:
        yield r


@pytest.mark.parametrize(("layout_id", "lang", "unit", "cv", "jd_file"), [
    ("din5008_de", "de", SENTENCE, "cv_de.txt", "jd_de.txt"),
    ("standard_en", "en", SENTENCE_EN, "cv_en.txt", "jd_en.txt"),
    ("modern_letter", "de", SENTENCE, "cv_de.txt", "jd_de.txt"),
    ("modern_letter", "en", SENTENCE_EN, "cv_en.txt", "jd_en.txt"),
    ("minimal_letter", "de", SENTENCE, "cv_de.txt", "jd_de.txt"),
    ("minimal_letter", "en", SENTENCE_EN, "cv_en.txt", "jd_en.txt"),
])  # fmt: skip
def test_a_350_word_letter_fits_one_page(renderer, layout_id, lang, unit, cv, jd_file) -> None:  # type: ignore[no-untyped-def]
    profile = parse_with_rules((ROOT / "tests/fixtures" / cv).read_text(encoding="utf-8"))
    jd = extract_jd((ROOT / "samples" / jd_file).read_text(encoding="utf-8"), None).jd
    per_paragraph = unit * 5
    paragraphs = [per_paragraph, per_paragraph, per_paragraph, per_paragraph]
    while words(paragraphs) > MAX_WORDS:
        paragraphs[-1] = " ".join(paragraphs[-1].split()[:-1])
    assert MAX_WORDS - 3 <= words(paragraphs) <= MAX_WORDS
    letter = LetterContent(
        language=lang, subject=subject_line(jd.role_title, jd.job_id, lang), salutation=salutation(jd.contact_person, lang),
        paragraphs=paragraphs, closing=CLOSING[lang],
    )  # fmt: skip
    layout = REGISTRY.get("letter", layout_id)
    opts = ApplicationOptions(
        language=lang, layout="x", include_photo=False, include_signature=False, place="Ort", date=date(2026, 11, 7),
        attachments=["Lebenslauf"],
    )  # fmt: skip

    def render(content: LetterContent, font_pt: float) -> bytes:
        return renderer.render(
            render_html(
                layout,
                letter_context(layout, content, profile, jd, opts, Assets(), font_pt=font_pt),
            )
        )

    fit = fit_pages(
        render,
        letter,
        target_pages=1,
        font_pt=layout.manifest.font.size_pt,
        min_pt=layout.manifest.font.min_size_pt,
    )
    assert analyse_pdf(fit.pdf).pages == 1 and fit.dropped == []
