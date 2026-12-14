"""Golden-file PDF tests: extracted text and layout metrics, never raw PDF bytes.

Update the goldens deliberately with: pytest tests/golden --update-golden
"""

import io
import itertools
import json
import re
from datetime import date
from pathlib import Path

import pdfplumber
import pypdf
import pytest
from PIL import Image

from tailrd.generate.cv_writer import write_cv
from tailrd.generate.fitter import drop_one, fit_pages
from tailrd.generate.letter_writer import write_letter
from tailrd.jd.extractor import extract_jd
from tailrd.lang.dates import has_foreign_date_format
from tailrd.models.documents import ApplicationOptions, CvContent, CvItem, CvSection
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context, letter_context
from tailrd.render.engine import TemplateRegistry, render_html
from tailrd.render.pdf import TEXT_X_TOLERANCE_RATIO, analyse_pdf, check_pdf

ROOT = Path(__file__).parent.parent.parent
GOLDEN = Path(__file__).parent / "files"
TODAY = date(2026, 11, 7)
TOLERANCE_MM = 1.5
# FreeType (Linux), DirectWrite (Windows), and CoreText (macOS) have slight glyph-advance
# differences (~0.5%) that can wrap a near-full line by +/-1 line (~4.2-5.4 mm).
LINE_WRAP_TOLERANCE_MM = 6.0
# Two-column layouts: (gutter_x_mm, full_width_header_y_mm) so text is extracted column by column
# instead of interleaving left and right lines across font engines.
TWO_COLUMN_SPLIT_MM: dict[str, tuple[float, float]] = {
    "modern_two_column": (74.0, 28.0),
    "dark_sidebar": (62.0, 0.0),
}
_URL_TAIL = re.compile(r"https?://\S+$")
_URL_CONT = re.compile(r"^[a-z0-9/_~.%-]+")
REGISTRY = TemplateRegistry()
MM = 25.4 / 72

DATA = {
    "de": ("cv_de.txt", "jd_de.txt", "München"),
    "en": ("cv_en.txt", "jd_en.txt", "Munich"),
}
CV_CASES = [
    (layout, lang)
    for layout in (
        "lebenslauf_de",
        "international_en",
        "ats_safe",
        "modern_two_column",
        "academic_compact",
        "executive_banner",
        "dark_sidebar",
        "minimal_centered",
    )
    for lang in ("de", "en")
]
LETTER_CASES = [
    ("din5008_de", "de"), ("standard_en", "en"),
    ("modern_letter", "de"), ("modern_letter", "en"), ("minimal_letter", "de"), ("minimal_letter", "en"),
]  # fmt: skip
ANCHORS = {
    "de": ["Lena", "Profil", "Berufserfahrung", "München,", "Bewerbung", "Sehr"],
    "en": ["Alex", "Summary", "Experience", "Munich,", "Application", "Dear"],
}


@pytest.fixture(scope="module")
def renderer():  # type: ignore[no-untyped-def]
    with ChromiumRenderer() as r:
        yield r


@pytest.fixture(scope="module")
def assets(tmp_path_factory: pytest.TempPathFactory) -> Assets:
    folder = tmp_path_factory.mktemp("assets")
    Image.new("RGB", (300, 400), (150, 160, 170)).save(folder / "photo.jpg", quality=85)
    sig = Image.new("RGBA", (450, 150), (0, 0, 0, 0))
    for x in range(20, 400):
        sig.putpixel((x, 60 + (x // 20) % 30), (20, 20, 120, 255))
    sig.save(folder / "signature.png")
    return Assets(folder / "photo.jpg", folder / "signature.png")


def load(lang: str):  # type: ignore[no-untyped-def]
    cv_file, jd_file, place = DATA[lang]
    profile = parse_with_rules((ROOT / "tests/fixtures" / cv_file).read_text(encoding="utf-8"))
    profile = set_value(profile, "personal.birth_date", "1990-01-31")
    profile = set_value(profile, "personal.nationality", "deutsch")
    jd = extract_jd((ROOT / "samples" / jd_file).read_text(encoding="utf-8"), None).jd
    return profile, jd, place


def options(layout: str, lang: str, place: str, **kw) -> ApplicationOptions:  # type: ignore[no-untyped-def]
    base = {
        "language": lang, "layout": layout, "include_photo": layout == "lebenslauf_de",
        "include_signature": layout == "lebenslauf_de", "place": place, "date": TODAY,
        "include_personal": {"birth_date", "nationality"}, "attachments": ["Lebenslauf", "Zeugnisse"] if lang == "de" else ["CV"],
        "include_interests": True,
    }  # fmt: skip
    return ApplicationOptions(**{**base, **kw})


def render_cv(
    renderer, layout_id: str, lang: str, assets: Assets, **kw
) -> tuple[bytes, ApplicationOptions]:  # type: ignore[no-untyped-def]
    profile, jd, place = load(lang)
    layout = REGISTRY.get("cv", layout_id)
    opts = options(layout_id, lang, place, **kw)
    cv = write_cv(
        profile,
        jd,
        None,
        lang,
        order=layout.manifest.experience_order,
        include_interests=True,
        today=TODAY,
    )  # type: ignore[arg-type]

    def render(content: CvContent, font_pt: float) -> bytes:
        return renderer.render(
            render_html(layout, cv_context(layout, content, profile, opts, assets, font_pt=font_pt))
        )

    m = layout.manifest
    fit = fit_pages(
        render,
        cv.cv,
        target_pages=cv.cv.page_target,
        font_pt=m.font.size_pt,
        min_pt=m.font.min_size_pt,
        drop=drop_one,
    )
    return fit.pdf, opts


def render_letter(renderer, layout_id: str, lang: str, assets: Assets) -> bytes:  # type: ignore[no-untyped-def]
    profile, jd, place = load(lang)
    layout = REGISTRY.get("letter", layout_id)
    letter = write_letter(profile, jd, None, lang)  # type: ignore[arg-type]
    ctx = letter_context(
        layout,
        letter.letter,
        profile,
        jd,
        options(layout_id, lang, place, include_signature=True),
        assets,
    )
    return renderer.render(render_html(layout, ctx))


def _extract_text(doc: pdfplumber.PDF, layout: str | None) -> str:
    split = TWO_COLUMN_SPLIT_MM.get(layout or "")
    if split is None:
        return "\n".join(
            page.extract_text(x_tolerance_ratio=TEXT_X_TOLERANCE_RATIO) or "" for page in doc.pages
        )
    split_x, top_y = split[0] / MM, split[1] / MM
    chunks: list[str] = []
    for page in doc.pages:
        w, h = float(page.width), float(page.height)
        regions = []
        if top_y > 0:
            regions.append((0.0, 0.0, w, min(top_y, h)))
        regions.append((0.0, top_y, min(split_x, w), h))
        regions.append((min(split_x, w), top_y, w, h))
        for bbox in regions:
            part = page.crop(bbox).extract_text(x_tolerance_ratio=TEXT_X_TOLERANCE_RATIO) or ""
            if part.strip():
                chunks.append(part)
    return "\n".join(chunks)


def snapshot(pdf: bytes, lang: str, layout: str | None = None) -> tuple[list[str], dict]:  # type: ignore[type-arg]
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        page = doc.pages[0]
        words = page.extract_words(x_tolerance_ratio=TEXT_X_TOLERANCE_RATIO)
        anchors = {}
        for a in ANCHORS[lang]:
            hit = next((w for w in words if w["text"].startswith(a)), None)
            if hit:
                anchors[a] = [round(float(hit["x0"]) * MM, 1), round(float(hit["top"]) * MM, 1)]
        images = [
            {"w": round(float(i["width"]) * MM, 1), "h": round(float(i["height"]) * MM, 1),
             "x": round(float(i["x0"]) * MM, 1), "y": round(float(i["top"]) * MM, 1)}
            for i in page.images
        ]  # fmt: skip
        metrics = {"pages": len(doc.pages), "page_mm": [round(float(page.width) * MM), round(float(page.height) * MM)],
                   "images": images, "anchors": anchors}  # fmt: skip
        text = _extract_text(doc, layout)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines() if ln.strip()]
    return lines, metrics


def _url_continues(out: str, nxt: str) -> bool:
    """CSS overflow-wrap: anywhere can split a narrow-column URL mid-word across lines."""
    return bool(
        _URL_TAIL.search(out)
        and not nxt.startswith(("http://", "https://", "·"))
        and _URL_CONT.match(nxt)
    )


def flow(lines: list[str]) -> str:
    """Text without line breaks, so another machine's font metrics do not change the result."""
    out = ""
    for ln in lines:
        out += ln if not out or out.endswith("-") or _url_continues(out, ln) else f" {ln}"
    return out


def compare(name: str, lines: list[str], metrics: dict, update: bool) -> None:  # type: ignore[type-arg]
    GOLDEN.mkdir(exist_ok=True)
    text_file, metric_file = GOLDEN / f"{name}.txt", GOLDEN / f"{name}.json"
    if update:
        text_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        metric_file.write_text(
            json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return
    if not text_file.exists() or not metric_file.exists():
        pytest.fail(f"No golden files for {name}. Run: pytest tests/golden --update-golden")
    expected_lines = text_file.read_text(encoding="utf-8").splitlines()
    assert flow(lines) == flow(expected_lines), f"text of {name} changed"
    expected = json.loads(metric_file.read_text(encoding="utf-8"))
    assert metrics["pages"] == expected["pages"] and metrics["page_mm"] == expected["page_mm"]
    assert len(metrics["images"]) == len(expected["images"])
    for got, want in zip(metrics["images"], expected["images"], strict=True):
        for key in ("w", "h", "x"):
            assert abs(got[key] - want[key]) <= TOLERANCE_MM, f"{name}: image {key} moved"
        y_tol = TOLERANCE_MM if want["y"] < 60 else LINE_WRAP_TOLERANCE_MM
        assert abs(got["y"] - want["y"]) <= y_tol, f"{name}: image y moved"
    assert metrics["anchors"].keys() == expected["anchors"].keys()
    for word, (x, y) in expected["anchors"].items():
        gx, gy = metrics["anchors"][word]
        assert abs(gx - x) <= TOLERANCE_MM, f"{name}: '{word}' x moved ({gx} vs {x})"
        assert abs(gy - y) <= LINE_WRAP_TOLERANCE_MM, f"{name}: '{word}' y moved ({gy} vs {y})"
    ordered = sorted(expected["anchors"].items(), key=lambda kv: (kv[1][1], kv[1][0]))
    for (w1, (x1, y1)), (w2, (x2, y2)) in itertools.pairwise(ordered):
        gy1, gy2 = metrics["anchors"][w1][1], metrics["anchors"][w2][1]
        if y2 - y1 > TOLERANCE_MM:
            assert gy2 > gy1, f"{name}: '{w2}' no longer below '{w1}'"
        if abs(x1 - x2) <= TOLERANCE_MM:
            assert abs((gy2 - gy1) - (y2 - y1)) <= LINE_WRAP_TOLERANCE_MM, (
                f"{name}: gap between '{w1}' and '{w2}' changed"
            )


def assert_one_language(text: str, lang: str, layout: str) -> None:
    other = {
        "de": ["Experience", "Education", "Skills", "Languages", "Summary"],
        "en": ["Berufserfahrung", "Ausbildung", "Kenntnisse", "Sprachen", "Profil"],
    }[lang]
    assert not [w for w in other if w in text], (layout, lang)
    assert not has_foreign_date_format(text, lang)  # type: ignore[arg-type]


@pytest.mark.parametrize(("layout", "lang"), CV_CASES)
def test_cv_golden(renderer, assets, update_golden, layout, lang) -> None:  # type: ignore[no-untyped-def]
    pdf, _ = render_cv(renderer, layout, lang, assets)
    lines, metrics = snapshot(pdf, lang, layout)
    assert_one_language(analyse_pdf(pdf).text, lang, layout)
    compare(f"cv_{layout}_{lang}", lines, metrics, update_golden)


@pytest.mark.parametrize(("layout", "lang"), LETTER_CASES)
def test_letter_golden(renderer, assets, update_golden, layout, lang) -> None:  # type: ignore[no-untyped-def]
    lines, metrics = snapshot(render_letter(renderer, layout, lang, assets), lang)
    compare(f"letter_{layout}_{lang}", lines, metrics, update_golden)


def test_every_layout_matches_the_brief_geometry(renderer, assets) -> None:  # type: ignore[no-untyped-def]
    pdf, _ = render_cv(renderer, "lebenslauf_de", "de", assets)
    _, metrics = snapshot(pdf, "de")
    photo = next(i for i in metrics["images"] if abs(i["w"] - 35) < 1)
    assert abs(photo["h"] - 45) < 1  # 3.5 x 4.5 cm
    assert photo["x"] + photo["w"] > 210 - 20 - 1  # top right of the page
    assert photo["y"] < 25
    sig = next(i for i in metrics["images"] if abs(i["w"] - 35) >= 1)
    assert sig["w"] <= 45.5 and sig["h"] <= 15.5
    letter = snapshot(render_letter(renderer, "din5008_de", "de", assets), "de")[1]
    subject_y = letter["anchors"]["Bewerbung"][1]
    date_y = letter["anchors"]["München,"][1]
    # recipient and date start below the sender block (DIN window from 45 mm), the subject follows
    # without a large gap and nothing overlaps
    assert date_y >= 45 and 10 <= subject_y - date_y <= 30
    assert abs(letter["anchors"]["Bewerbung"][0] - 25) < 1.5
    assert letter["anchors"]["München,"][0] > 125


@pytest.mark.parametrize(
    ("layout", "lang"), [(layout, "de") for layout, lang in CV_CASES if lang == "de"]
)
def test_umlauts_render_and_fonts_are_embedded(renderer, layout, lang, assets) -> None:  # type: ignore[no-untyped-def]
    text = "Größe, Äpfel, Öl, Übung: ä ö ü Ä Ö Ü ß €"
    profile, _jd, place = load(lang)
    m = REGISTRY.get("cv", layout)
    cv = CvContent(
        language=lang,
        summary=text,
        sections=[
            CvSection(
                key="experience",
                items=[
                    CvItem(
                        title="Entwicklerin",
                        subtitle="Müller & Söhne GmbH",
                        start="2020-01",
                        bullets=[text],
                    )
                ],
            )
        ],
    )  # type: ignore[arg-type]
    pdf = renderer.render(
        render_html(m, cv_context(m, cv, profile, options(layout, lang, place), assets))
    )
    report = analyse_pdf(pdf)
    assert report.text.count(text) == 2, report.text  # summary and bullet, character for character
    assert "Müller & Söhne GmbH" in report.text and report.all_fonts_embedded


@pytest.mark.parametrize("lang", ["de", "en"])
def test_text_is_extractable_in_logical_order_with_photo_and_signature(
    renderer, assets, lang
) -> None:  # type: ignore[no-untyped-def]
    pdf, _ = render_cv(renderer, "lebenslauf_de", lang, assets)
    report = analyse_pdf(pdf)
    assert report.images == 2
    expected = {
        "de": [
            "Lena Schneider",
            "Profil",
            "Berufserfahrung",
            "Rheinwerk Logistik GmbH",
            "Ausbildung",
            "Kenntnisse",
            "Sprachen",
            "München, 07.11.2026",
        ],
        "en": [
            "Alex Morgan",
            "Summary",
            "Experience",
            "BrightMart Ltd",
            "Education",
            "Skills",
            "Languages",
            "Munich, 7 November 2026",
        ],
    }[lang]
    positions = [report.text.find(item) for item in expected]
    assert all(p >= 0 for p in positions), dict(zip(expected, positions, strict=True))
    assert positions == sorted(positions)
    letter = analyse_pdf(
        render_letter(renderer, "din5008_de" if lang == "de" else "standard_en", lang, assets)
    )
    assert (letter.images == 1 and "Kennziffer" in letter.text) or "Ref." in letter.text


@pytest.mark.parametrize("lang", ["de", "en"])
def test_ats_safe_has_no_images_or_tables(renderer, assets, lang) -> None:  # type: ignore[no-untyped-def]
    layout = REGISTRY.get("cv", "ats_safe")
    profile, jd, place = load(lang)
    opts = options("ats_safe", lang, place, include_photo=True, include_signature=True)
    cv = write_cv(profile, jd, None, lang, order="chronological", today=TODAY)  # type: ignore[arg-type]
    html = render_html(layout, cv_context(layout, cv.cv, profile, opts, assets))
    assert "<img" not in html and "<table" not in html and "data:image" not in html
    pdf = renderer.render(html)
    report = analyse_pdf(pdf)
    assert report.images == 0
    check_pdf(report, layout.manifest, expected_images=0)
    reader = pypdf.PdfReader(io.BytesIO(pdf))
    for page in reader.pages:
        xobjects = (page.get("/Resources") or {}).get("/XObject")  # type: ignore[union-attr]
        if xobjects:
            assert not [
                x
                for x in xobjects.get_object().values()
                if x.get_object().get("/Subtype") == "/Image"
            ]
    assert "Alex" in report.text or "Lena" in report.text


def test_flow_normalizes_mid_word_url_wraps() -> None:
    linux = ["https://linkedin.com/in/alexmo", "rgan-example", "Skills", "Python"]
    windows = ["https://linkedin.com/in/alexm", "organ-example", "Skills", "Python"]
    assert flow(linux) == flow(windows)
    assert flow(linux) == "https://linkedin.com/in/alexmorgan-example Skills Python"
    assert flow(["https://github.com/a", "https://github.com/b"]) == (
        "https://github.com/a https://github.com/b"
    )


def test_compare_tolerates_one_line_wrap_but_rejects_layout_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(globals(), "GOLDEN", tmp_path)
    lines = ["Lena Schneider", "Profil", "Berufserfahrung"]
    base = {
        "pages": 1,
        "page_mm": [210, 297],
        "images": [],
        "anchors": {"Lena": [18.0, 20.0], "Profil": [18.0, 40.3], "Berufserfahrung": [18.0, 62.5]},
    }
    compare("sample", lines, base, update=True)

    # Single-line wrap below header (+4.2 mm on subsequent anchors) stays green.
    wrapped = {
        **base,
        "anchors": {"Lena": [18.0, 20.0], "Profil": [18.0, 44.5], "Berufserfahrung": [18.0, 67.0]},
    }
    compare("sample", lines, wrapped, update=False)

    # Horizontal margin/column drift still fails strictly.
    x_moved = {
        **base,
        "anchors": {"Lena": [18.0, 20.0], "Profil": [22.0, 40.3], "Berufserfahrung": [18.0, 62.5]},
    }
    with pytest.raises(AssertionError, match="x moved"):
        compare("sample", lines, x_moved, update=False)

    # Large vertical shift (> 1 wrapped line) still fails.
    y_broken = {
        **base,
        "anchors": {"Lena": [18.0, 20.0], "Profil": [18.0, 50.0], "Berufserfahrung": [18.0, 72.0]},
    }
    with pytest.raises(AssertionError, match="y moved"):
        compare("sample", lines, y_broken, update=False)
