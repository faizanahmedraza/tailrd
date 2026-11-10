"""Word (.docx) versions of the CV and the letter, built from the same content as the PDFs."""

from __future__ import annotations

import io
from datetime import date

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Mm, Pt

from tailrd.lang.closings import parse_contact, place_date_line
from tailrd.lang.labels import labels
from tailrd.models.documents import ApplicationOptions, CvContent, LetterContent
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.profile.views import personal_for_cv
from tailrd.render.context import Formatter, contact_view
from tailrd.render.manifest import Manifest


def _new_document(manifest: Manifest, font_pt: float) -> DocxDocument:
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    margins = manifest.page.margin_mm
    section.top_margin, section.bottom_margin = Mm(margins.top), Mm(margins.bottom)
    section.left_margin, section.right_margin = Mm(margins.left), Mm(margins.right)
    normal = doc.styles["Normal"]
    normal.font.name = manifest.font.family
    normal.font.size = Pt(font_pt)
    normal.paragraph_format.space_after = Pt(2)
    return doc


def _bytes(doc: DocxDocument) -> bytes:
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def cv_to_docx(
    cv: CvContent,
    profile: Profile,
    options: ApplicationOptions,
    manifest: Manifest,
    font_pt: float | None = None,
) -> bytes:
    """Plain, ATS-friendly Word CV: real headings and bullets, no images, no tables."""
    lang = cv.language
    lab = labels(lang)
    fmt = Formatter(lang)
    contact = contact_view(profile)
    doc = _new_document(manifest, font_pt or manifest.font.size_pt)

    doc.add_heading(contact.name, level=1)
    parts = [
        contact.email,
        contact.phone,
        ", ".join(contact.address_lines),
        *[u for _, u in contact.links],
    ]
    doc.add_paragraph(" | ".join(p for p in parts if p))

    allowed = {f for f in options.include_personal if f in manifest.personal_fields_allowed}
    personal = personal_for_cv(profile, allowed)
    if personal:
        doc.add_heading(lab["personal"], level=2)
        for key, value in personal.items():
            shown = fmt.date(date.fromisoformat(value)) if key == "birth_date" else value
            doc.add_paragraph(f"{lab[key]}: {shown}")

    if cv.summary:
        doc.add_heading(lab["summary"], level=2)
        doc.add_paragraph(cv.summary)

    for section in cv.sections:
        if section.key == "summary" or not section.items:
            continue
        doc.add_heading(lab[section.key], level=2)
        if section.key == "languages":
            doc.add_paragraph(", ".join(f"{i.title} ({i.text})" for i in section.items))
            continue
        for item in section.items:
            head = ", ".join(p for p in (item.title, item.subtitle, item.location) if p)
            if section.key == "skills":
                doc.add_paragraph(f"{item.title + ': ' if item.title else ''}{item.text}")
                continue
            if head:
                doc.add_paragraph().add_run(head).bold = True
            when = (
                fmt.month(item.start)
                if section.key == "certifications"
                else fmt.period(item.start, item.end, item.open_end)
            )
            if when:
                doc.add_paragraph(when)
            if item.text:
                prefix = f"{lab['grade']}: " if section.key == "education" else ""
                doc.add_paragraph(f"{prefix}{item.text}")
            for bullet in item.bullets:
                doc.add_paragraph(bullet, style="List Bullet")
    return _bytes(doc)


def letter_to_docx(
    letter: LetterContent,
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    manifest: Manifest,
    font_pt: float | None = None,
) -> bytes:
    lab = labels(letter.language)
    contact = contact_view(profile)
    doc = _new_document(manifest, font_pt or manifest.font.size_pt)

    for line in (contact.name, *contact.address_lines, contact.phone, contact.email):
        if line:
            doc.add_paragraph(line).paragraph_format.space_after = Pt(0)
    doc.add_paragraph()

    recipient = [jd.company]
    named = parse_contact(jd.contact_person) if jd.contact_person else None
    if named and named.last:
        recipient.append(" ".join(p for p in (named.form, named.full) if p))
    for line in recipient:
        doc.add_paragraph(line).paragraph_format.space_after = Pt(0)

    dated = doc.add_paragraph(place_date_line(options.place, options.date, letter.language))
    dated.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    doc.add_paragraph().add_run(letter.subject).bold = True
    doc.add_paragraph(letter.salutation)
    for paragraph in letter.paragraphs:
        doc.add_paragraph(paragraph)
    doc.add_paragraph(letter.closing)
    doc.add_paragraph(contact.name)
    if options.start_date:
        doc.add_paragraph(f"{lab['start_date']}: {options.start_date}")
    if options.attachments:
        doc.add_paragraph(f"{lab['enclosures']}: {', '.join(options.attachments)}")
    return _bytes(doc)
