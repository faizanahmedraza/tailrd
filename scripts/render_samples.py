"""Dev helper: render every layout with the sample data to PDF and PNG for a visual check.

Usage: python scripts/render_samples.py <output folder>
"""

import sys
from datetime import date
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

from tailrd.generate.cv_writer import write_cv
from tailrd.generate.letter_writer import write_letter
from tailrd.jd.extractor import extract_jd
from tailrd.models.documents import ApplicationOptions
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context, letter_context
from tailrd.render.engine import TemplateRegistry, render_html
from tailrd.render.pdf import analyse_pdf

root = Path(__file__).resolve().parents[1]
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)

photo = out / "photo.jpg"
img = Image.new("RGB", (300, 400), (170, 185, 200))
ImageDraw.Draw(img).ellipse((90, 70, 210, 210), fill=(120, 130, 140))
img.save(photo, quality=85)
sig = out / "signature.png"
s = Image.new("RGBA", (450, 150), (0, 0, 0, 0))
ImageDraw.Draw(s).line(
    [(10, 100), (80, 30), (140, 110), (220, 40), (300, 100), (420, 60)],
    fill=(20, 20, 120, 255),
    width=5,
)
s.save(sig)
assets = Assets(photo, sig)

registry = TemplateRegistry()
print("template errors:", registry.errors)
cases = [
    ("lebenslauf_de", "de", "cv_de.txt", "jd_de.txt", True),
    ("ats_safe", "de", "cv_de.txt", "jd_de.txt", False),
    ("international_en", "en", "cv_en.txt", "jd_en.txt", False),
    ("international_en", "en", "cv_en.txt", "jd_en.txt", True),
    ("ats_safe", "en", "cv_en.txt", "jd_en.txt", False),
]
with ChromiumRenderer() as r:
    for layout_id, lang, cv_file, jd_file, photo_on in cases:
        profile = parse_with_rules((root / "tests/fixtures" / cv_file).read_text(encoding="utf-8"))
        jd = extract_jd((root / "samples" / jd_file).read_text(encoding="utf-8"), None).jd
        opts = ApplicationOptions(
            language=lang,
            layout=layout_id,
            include_photo=photo_on,
            include_signature=layout_id == "lebenslauf_de",
            place="München" if lang == "de" else "Munich",
            date=date(2026, 11, 7),
            include_personal={"birth_date", "nationality"}
            if layout_id == "lebenslauf_de"
            else set(),
            attachments=["Lebenslauf", "Zeugnisse"] if lang == "de" else ["CV"],
            include_interests=True,
        )
        layout = registry.get("cv", layout_id)
        cv = write_cv(
            profile,
            jd,
            None,
            lang,
            order=layout.manifest.experience_order,
            include_interests=True,
            today=date(2026, 11, 7),
        )
        html = render_html(layout, cv_context(layout, cv.cv, profile, opts, assets))
        letter_layout = registry.get("letter", "din5008_de" if lang == "de" else "standard_en")
        letter = write_letter(profile, jd, None, lang)
        letter_html = render_html(
            letter_layout, letter_context(letter_layout, letter.letter, profile, jd, opts, assets)
        )
        for name, html_doc in (
            (f"cv_{layout_id}_{lang}{'_photo' if photo_on else ''}", html),
            (f"letter_{lang}{'_photo' if photo_on else ''}", letter_html),
        ):
            pdf = r.render(html_doc)
            (out / f"{name}.pdf").write_bytes(pdf)
            rep = analyse_pdf(pdf)
            doc = pdfium.PdfDocument(pdf)
            doc[0].render(scale=1.2).to_pil().save(out / f"{name}.png")
            print(
                name,
                "pages:",
                rep.pages,
                "images:",
                rep.images,
                "fonts embedded:",
                rep.all_fonts_embedded,
            )
