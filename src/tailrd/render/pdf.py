"""PDF output: renderer interface, structural checks, Chromium implementation."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Protocol

import pdfplumber
import pypdf
from pdfminer.pdfparser import PDFSyntaxError
from pypdf.generic import DictionaryObject, NameObject

from tailrd.errors import RenderError
from tailrd.render.manifest import Manifest


def _rename_aa_font(obj: DictionaryObject) -> None:
    """Rename subset font prefixes starting with /AA (e.g. /AAAAAA+...) so strict PDF rules
    never misread them as the PDF /AA (Additional Actions) script trigger."""
    for key in ("/BaseFont", "/FontName"):
        val = obj.get(key)
        if isinstance(val, NameObject) and str(val).startswith("/AA") and "+" in str(val):
            obj[NameObject(key)] = NameObject("/B" + str(val)[2:])


def sanitize_pdf(data: bytes) -> bytes:
    """Rewrite a Chromium PDF without structure trees, Chromium metadata, or /AA font prefixes."""
    reader = pypdf.PdfReader(io.BytesIO(data))
    writer = pypdf.PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    for page in writer.pages:
        resources = page.get("/Resources")
        fonts = resources.get_object().get("/Font") if resources else None
        if fonts is None:
            continue
        for ref in fonts.get_object().values():
            font = ref.get_object()
            if isinstance(font, DictionaryObject):
                _rename_aa_font(font)
                descendants = font.get("/DescendantFonts")
                if descendants is not None:
                    for dref in descendants.get_object():
                        desc = dref.get_object()
                        if isinstance(desc, DictionaryObject):
                            _rename_aa_font(desc)
                            fdesc = desc.get("/FontDescriptor")
                            if fdesc is not None and isinstance(
                                fdesc.get_object(), DictionaryObject
                            ):
                                _rename_aa_font(fdesc.get_object())
                fdesc = font.get("/FontDescriptor")
                if fdesc is not None and isinstance(fdesc.get_object(), DictionaryObject):
                    _rename_aa_font(fdesc.get_object())
    writer.add_metadata({"/Producer": "", "/Creator": ""})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class PdfRenderer(Protocol):
    def render(self, html: str) -> bytes: ...


@dataclass
class PdfReport:
    pages: int
    text: str
    fonts: list[tuple[str, bool]] = field(default_factory=list)  # (name, embedded)
    image_sizes: list[tuple[float, float]] = field(default_factory=list)  # in mm
    last_page_lines: int = 0  # text lines on the final page

    @property
    def images(self) -> int:
        return len(self.image_sizes)

    @property
    def all_fonts_embedded(self) -> bool:
        return bool(self.fonts) and all(embedded for _, embedded in self.fonts)


def _fonts(reader: pypdf.PdfReader) -> list[tuple[str, bool]]:
    seen: dict[str, bool] = {}
    for page in reader.pages:
        resources = page.get("/Resources")
        fonts = resources.get_object().get("/Font") if resources else None
        if fonts is None:
            continue
        for ref in fonts.get_object().values():
            font = ref.get_object()
            name = str(font.get("/BaseFont", "?")).lstrip("/")
            if font.get("/Subtype") == "/Type3":
                seen.setdefault(name, True)
                continue
            descendants = font.get("/DescendantFonts")
            target = descendants.get_object()[0].get_object() if descendants else font
            descriptor = target.get("/FontDescriptor")
            embedded = False
            if descriptor is not None:
                d = descriptor.get_object()
                embedded = any(key in d for key in ("/FontFile", "/FontFile2", "/FontFile3"))
            seen[name] = seen.get(name, True) and embedded
    return list(seen.items())


TEXT_X_TOLERANCE_RATIO = 0.18  # scales space detection with font size (handles tracked headings)


def analyse_pdf(data: bytes) -> PdfReport:
    """Page count, text, fonts and images of a PDF."""
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        fonts = _fonts(reader)
        with pdfplumber.open(io.BytesIO(data)) as doc:
            text = "\n".join(
                page.extract_text(x_tolerance_ratio=TEXT_X_TOLERANCE_RATIO) or ""
                for page in doc.pages
            )
            last = (
                (doc.pages[-1].extract_text(x_tolerance_ratio=TEXT_X_TOLERANCE_RATIO) or "")
                if doc.pages
                else ""
            )
            last_lines = len([ln for ln in last.splitlines() if ln.strip()])
            images = [
                (float(img["width"]) / 72 * 25.4, float(img["height"]) / 72 * 25.4)
                for page in doc.pages
                for img in page.images
            ]
            return PdfReport(len(doc.pages), text, fonts, images, last_lines)
    except (pypdf.errors.PyPdfError, PDFSyntaxError, ValueError, KeyError, OSError) as exc:
        raise RenderError("The generated PDF could not be checked.", detail=str(exc)) from exc


def last_page_fill(data: bytes) -> float:
    """How far down the last page the text reaches, from 0 (top) to 1 (bottom edge)."""
    try:
        with pdfplumber.open(io.BytesIO(data)) as doc:
            page = doc.pages[-1]
            words = page.extract_words()
            return max((float(w["bottom"]) for w in words), default=0.0) / float(page.height)
    except (PDFSyntaxError, ValueError, KeyError, IndexError, OSError) as exc:
        raise RenderError("The generated PDF could not be checked.", detail=str(exc)) from exc


def check_pdf(report: PdfReport, manifest: Manifest, *, expected_images: int) -> None:
    """Fail loudly when a PDF breaks the rules: embedded fonts, text layer, only expected images."""
    if not report.text.strip():
        raise RenderError("The PDF has no selectable text.")
    if not report.all_fonts_embedded:
        bad = ", ".join(n for n, ok in report.fonts if not ok) or "none found"
        raise RenderError(f"The PDF does not embed all fonts ({bad}).")
    if not manifest.images_allowed and report.images:
        raise RenderError("This layout must not contain any image, but the PDF has one.")
    if report.images != expected_images:
        raise RenderError(
            f"The PDF has {report.images} images but {expected_images} were expected "
            "(only the photo and the signature may be images)."
        )
