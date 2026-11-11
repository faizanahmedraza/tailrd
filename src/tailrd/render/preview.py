"""Small PNG previews of the CV layouts, rendered from made-up sample data and cached on disk."""

from __future__ import annotations

import hashlib
import io
import tempfile
import threading
from datetime import date
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

from tailrd.errors import RenderError
from tailrd.generate.cv_writer import write_cv
from tailrd.jd.extractor import extract_jd
from tailrd.models.documents import ApplicationOptions, Lang
from tailrd.paths import PREVIEW_DIR
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context
from tailrd.render.engine import Layout, TemplateRegistry, render_html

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
    h.update(f"{lang}-{PAGE_SCALE}-v1".encode())
    return h.hexdigest()[:12]


def _placeholder_photo(folder: Path) -> Path:
    path = folder / "photo.png"
    img = Image.new("RGB", (300, 400), (206, 213, 222))
    draw = ImageDraw.Draw(img)
    draw.ellipse((100, 90, 200, 190), fill=(150, 160, 175))
    draw.ellipse((55, 215, 245, 470), fill=(150, 160, 175))
    img.save(path)
    return path


def _render_png(layout: Layout, lang: Lang) -> bytes:
    cv_text = (PREVIEW_DIR / f"cv_{lang}.txt").read_text(encoding="utf-8")
    jd_text = (PREVIEW_DIR / f"jd_{lang}.txt").read_text(encoding="utf-8")
    profile = parse_with_rules(cv_text)
    jd = extract_jd(jd_text, None).jd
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
            pdf = renderer.render(render_html(layout, ctx))
    page = pdfium.PdfDocument(pdf)[0]
    buffer = io.BytesIO()
    page.render(scale=PAGE_SCALE).to_pil().convert("RGB").save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def layout_preview_png(
    registry: TemplateRegistry, layout_id: str, lang: Lang, cache_dir: Path
) -> bytes:
    """PNG of the layout filled with sample data. Raises RenderError if it cannot be drawn."""
    layout = registry.get("cv", layout_id)
    if lang not in layout.manifest.languages:
        lang = layout.manifest.languages[0]
    cache_file = cache_dir / f"{layout_id}-{lang}-{_digest(layout, lang)}.png"
    if cache_file.is_file():
        return cache_file.read_bytes()
    with _lock:
        if cache_file.is_file():
            return cache_file.read_bytes()
        cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            png = _render_png(layout, lang)
        except (OSError, ValueError) as exc:
            raise RenderError("The layout preview could not be drawn.", detail=str(exc)) from exc
        cache_file.write_bytes(png)
        return png
