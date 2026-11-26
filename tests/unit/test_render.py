import shutil
from datetime import date
from pathlib import Path

import pytest
from PIL import Image

from tailrd.errors import RenderError
from tailrd.models.documents import ApplicationOptions, CvContent, CvItem, CvSection
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context
from tailrd.render.engine import Layout, TemplateRegistry, render_html
from tailrd.render.pdf import analyse_pdf, check_pdf

FIXTURES = Path(__file__).parent.parent / "fixtures"
TEMPLATES = FIXTURES / "templates"
PROFILE = parse_with_rules((FIXTURES / "cv_de.txt").read_text(encoding="utf-8"))


def options(**kw) -> ApplicationOptions:  # type: ignore[no-untyped-def]
    base = {
        "language": "de", "layout": "mini", "include_photo": False, "include_signature": False,
        "place": "München", "date": date(2026, 11, 7),
    }  # fmt: skip
    return ApplicationOptions(**{**base, **kw})


def cv(lang: str = "de", summary: str = "Größe, Äpfel, Öl, Übung: ä ö ü ß") -> CvContent:
    return CvContent(
        language=lang,  # type: ignore[arg-type]
        summary=summary,
        sections=[
            CvSection(
                key="experience",
                items=[CvItem(title="Entwicklerin", subtitle="Rheinwerk GmbH", start="2021-03", open_end=True,
                              bullets=["Schnittstellen entwickelt"])],
            )
        ],
    )  # fmt: skip


def test_registry_loads_valid_layouts_and_reports_broken_ones(tmp_path: Path) -> None:
    root = tmp_path / "templates"
    shutil.copytree(TEMPLATES, root)
    (root / "cv" / "nostyle").mkdir()
    (root / "cv" / "nostyle" / "manifest.json").write_text("{}", encoding="utf-8")
    bad = root / "cv" / "badid"
    shutil.copytree(root / "cv" / "mini", bad)
    reg = TemplateRegistry(root)
    assert [m.id for m in reg.list("cv")] == ["mini"] and reg.list("letter") == []
    assert "cv/nostyle" in reg.errors and "missing" in reg.errors["cv/nostyle"]
    assert "cv/badid" in reg.errors and "must match the folder" in reg.errors["cv/badid"]
    with pytest.raises(RenderError, match="Available: mini"):
        reg.get("cv", "other")


def test_adding_a_folder_adds_a_layout_without_code_changes(tmp_path: Path) -> None:
    root = tmp_path / "templates"
    shutil.copytree(TEMPLATES, root)
    assert [m.id for m in TemplateRegistry(root).list("cv")] == ["mini"]
    new = root / "cv" / "second"
    shutil.copytree(root / "cv" / "mini", new)
    manifest = (
        (new / "manifest.json")
        .read_text(encoding="utf-8")
        .replace('"id": "mini"', '"id": "second"')
    )
    (new / "manifest.json").write_text(manifest, encoding="utf-8")
    assert [m.id for m in TemplateRegistry(root).list("cv")] == ["mini", "second"]


def test_invalid_manifest_gives_a_clear_error(tmp_path: Path) -> None:
    root = tmp_path / "templates"
    shutil.copytree(TEMPLATES, root)
    path = root / "cv" / "mini" / "manifest.json"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"kind": "cv"', '"kind": "poster"'),
        encoding="utf-8",
    )
    reg = TemplateRegistry(root)
    assert reg.list("cv") == [] and "invalid manifest.json" in reg.errors["cv/mini"]


def test_html_is_escaped_and_typos_are_errors() -> None:
    layout = TemplateRegistry(TEMPLATES).get("cv", "mini")
    ctx = cv_context(
        layout, cv(summary="<script>alert(1)</script> & Co"), PROFILE, options(), Assets()
    )
    html = render_html(layout, ctx)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    broken = {k: v for k, v in ctx.items() if k != "labels"}
    with pytest.raises(RenderError, match="could not be rendered"):
        render_html(layout, broken)


def test_context_filters_personal_fields_and_images() -> None:
    layout = TemplateRegistry(TEMPLATES).get("cv", "mini")
    p = set_value(PROFILE, "personal.birth_date", "1990-01-31")
    p = set_value(p, "personal.nationality", "deutsch")
    p = set_value(p, "personal.marital_status", "ledig")
    none = cv_context(layout, cv(), p, options(), Assets())
    assert none["personal"] == {} and none["assets"] == {"photo": None, "signature": None}
    some = cv_context(
        layout, cv(), p, options(include_personal={"birth_date", "marital_status"}), Assets()
    )
    assert some["personal"] == {
        "Geburtsdatum": "31.01.1990"
    }  # marital status is not allowed by the layout
    german_only = Layout(layout.manifest.model_copy(update={"languages": ["de"]}), layout.path)
    with pytest.raises(RenderError, match="does not support EN"):
        cv_context(german_only, cv("en"), p, options(), Assets())


@pytest.fixture(scope="module")
def renderer():  # type: ignore[no-untyped-def]
    with ChromiumRenderer() as r:
        yield r


def make_images(tmp_path: Path) -> Assets:
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (300, 400), (120, 90, 60)).save(photo, quality=85)
    sig = tmp_path / "signature.png"
    Image.new("RGBA", (450, 150), (0, 0, 0, 0)).save(sig)
    return Assets(photo, sig)


def test_pdf_umlauts_fonts_and_text_layer(renderer) -> None:  # type: ignore[no-untyped-def]
    layout = TemplateRegistry(TEMPLATES).get("cv", "mini")
    html = render_html(layout, cv_context(layout, cv(), PROFILE, options(), Assets()))
    report = analyse_pdf(renderer.render(html))
    assert report.pages == 1 and report.images == 0
    assert "Größe, Äpfel, Öl, Übung: ä ö ü ß" in report.text
    assert "03/2021 – heute" in report.text and "München, 07.11.2026" in report.text
    assert report.all_fonts_embedded and any(
        "SourceSans3" in n.replace(" ", "") for n, _ in report.fonts
    )
    check_pdf(report, layout.manifest, expected_images=0)


def test_photo_and_signature_are_the_only_images(renderer, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    layout = TemplateRegistry(TEMPLATES).get("cv", "mini")
    opts = options(include_photo=True, include_signature=True)
    html = render_html(layout, cv_context(layout, cv(), PROFILE, opts, make_images(tmp_path)))
    report = analyse_pdf(renderer.render(html))
    assert report.images == 2 and "Größe, Äpfel" in report.text  # text stays extractable
    sizes = sorted((round(w), round(h)) for w, h in report.image_sizes)
    assert (35, 45) in sizes
    check_pdf(report, layout.manifest, expected_images=2)
    with pytest.raises(RenderError, match="2 images but 0"):
        check_pdf(report, layout.manifest, expected_images=0)


def test_check_pdf_rejects_images_in_an_image_free_layout(renderer, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    layout = TemplateRegistry(TEMPLATES).get("cv", "mini")
    html = render_html(
        layout,
        cv_context(layout, cv(), PROFILE, options(include_photo=True), make_images(tmp_path)),
    )
    report = analyse_pdf(renderer.render(html))
    strict = layout.manifest.model_copy(update={"images_allowed": []})
    with pytest.raises(RenderError, match="must not contain any image"):
        check_pdf(report, strict, expected_images=0)


def test_sanitized_pdf_has_no_aa_tokens_or_chromium_metadata(renderer) -> None:  # type: ignore[no-untyped-def]
    import io

    import pypdf

    layout = TemplateRegistry(TEMPLATES).get("cv", "mini")
    html = render_html(layout, cv_context(layout, cv(), PROFILE, options(), Assets()))
    pdf_bytes = renderer.render(html)
    assert b"/AA" not in pdf_bytes
    assert b"/StructTreeRoot" not in pdf_bytes
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    meta = reader.metadata or {}
    assert "Chromium" not in str(meta.get("/Creator", ""))
    assert "Skia" not in str(meta.get("/Producer", ""))
