"""Small PNG previews of CV and letter layouts, rendered from made-up sample data and cached on disk."""

from __future__ import annotations

import hashlib
import io
import tempfile
import threading
from datetime import date
from pathlib import Path
from typing import Literal

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

from tailrd.errors import RenderError
from tailrd.generate.cv_writer import write_cv
from tailrd.jd.extractor import extract_jd
from tailrd.lang.closings import CLOSING, salutation, subject_line
from tailrd.models.documents import ApplicationOptions, Lang, LetterContent
from tailrd.paths import PREVIEW_DIR
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context, letter_context
from tailrd.render.engine import Layout, TemplateRegistry, render_html

Kind = Literal["cv", "letter"]
PREVIEW_DAY = date(2026, 1, 15)
PAGE_SCALE = 1.1  # about 650 x 920 px for A4, sharp enough to read the structure
_lock = threading.Lock()  # one browser at a time; previews are rare and cached


def _digest(layout: Layout, lang: Lang) -> str:
    h = hashlib.sha1(usedforsecurity=False)
    for path in sorted(layout.path.glob("*")):
        if path.is_file():
            h.update(path.read_bytes())
    for path in sorted(PREVIEW_DIR.glob("*")):
        h.update(path.read_bytes())
    h.update(f"{lang}-{PAGE_SCALE}-v2".encode())
    return h.hexdigest()[:12]


def _placeholder_photo(folder: Path) -> Path:
    path = folder / "photo.png"
    img = Image.new("RGB", (300, 400), (206, 213, 222))
    draw = ImageDraw.Draw(img)
    draw.ellipse((100, 90, 200, 190), fill=(150, 160, 175))
    draw.ellipse((55, 215, 245, 470), fill=(150, 160, 175))
    img.save(path)
    return path


def _placeholder_signature(folder: Path) -> Path:
    path = folder / "signature.png"
    img = Image.new("RGBA", (450, 150), (0, 0, 0, 0))
    ImageDraw.Draw(img).line(
        [(10, 100), (80, 30), (140, 110), (220, 40), (300, 100), (420, 60)],
        fill=(20, 20, 120, 255),
        width=5,
    )
    img.save(path)
    return path


def _to_png(pdf: bytes) -> bytes:
    page = pdfium.PdfDocument(pdf)[0]
    buffer = io.BytesIO()
    page.render(scale=PAGE_SCALE).to_pil().convert("RGB").save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _render_cv(layout: Layout, lang: Lang) -> bytes:
    profile = parse_with_rules((PREVIEW_DIR / f"cv_{lang}.txt").read_text(encoding="utf-8"))
    jd = extract_jd((PREVIEW_DIR / f"jd_{lang}.txt").read_text(encoding="utf-8"), None).jd
    m = layout.manifest
    cv = write_cv(
        profile, jd, None, lang, order=m.experience_order, include_interests=True, today=PREVIEW_DAY
    )
    with tempfile.TemporaryDirectory() as folder:
        photo = (
            _placeholder_photo(Path(folder))
            if m.photo.supported and "photo" in m.images_allowed
            else None
        )
        options = ApplicationOptions(
            language=lang, layout=m.id, include_photo=photo is not None, include_signature=False,
            place="", date=PREVIEW_DAY, include_interests=True,
        )  # fmt: skip
        ctx = cv_context(layout, cv.cv, profile, options, Assets(photo, None))
        with ChromiumRenderer() as renderer:
            return _to_png(renderer.render(render_html(layout, ctx)))


def _render_letter(layout: Layout, lang: Lang) -> bytes:
    profile = parse_with_rules((PREVIEW_DIR / f"cv_{lang}.txt").read_text(encoding="utf-8"))
    jd = extract_jd((PREVIEW_DIR / f"jd_{lang}.txt").read_text(encoding="utf-8"), None).jd
    paragraphs = [
        p.strip()
        for p in (PREVIEW_DIR / f"letter_{lang}.txt").read_text(encoding="utf-8").split("\n\n")
        if p.strip()
    ]
    letter = LetterContent(
        language=lang,
        subject=subject_line(
            jd.role_title, jd.job_id, lang, job_id_generated=False, include_ref=True
        ),
        salutation=salutation(jd.contact_person, lang),
        paragraphs=paragraphs,
        closing=CLOSING[lang],
    )
    m = layout.manifest
    with tempfile.TemporaryDirectory() as folder:
        signature = _placeholder_signature(Path(folder)) if m.signature.supported else None
        options = ApplicationOptions(
            language=lang, layout="", letter_layout=m.id, include_photo=False,
            include_signature=signature is not None, place=profile.contact.address.city or "",
            date=PREVIEW_DAY,
        )  # fmt: skip
        ctx = letter_context(layout, letter, profile, jd, options, Assets(None, signature))
        with ChromiumRenderer() as renderer:
            return _to_png(renderer.render(render_html(layout, ctx)))


def layout_preview_png(
    registry: TemplateRegistry, layout_id: str, lang: Lang, cache_dir: Path, kind: Kind = "cv"
) -> bytes:
    """PNG of the layout filled with sample data. Raises RenderError if it cannot be drawn."""
    layout = registry.get(kind, layout_id)
    if lang not in layout.manifest.languages:
        lang = layout.manifest.languages[0]
    cache_file = cache_dir / f"{kind}-{layout_id}-{lang}-{_digest(layout, lang)}.png"
    if cache_file.is_file():
        return cache_file.read_bytes()
    with _lock:
        if cache_file.is_file():
            return cache_file.read_bytes()
        cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            png = (_render_letter if kind == "letter" else _render_cv)(layout, lang)
        except (OSError, ValueError) as exc:
            raise RenderError("The layout preview could not be drawn.", detail=str(exc)) from exc
        cache_file.write_bytes(png)
        return png
