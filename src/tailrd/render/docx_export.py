"""Word (.docx) versions of the CV and the letter.

They follow the layout the PDF uses: the same fonts, colours, columns, photo and signature, built
from the same content, so the Word file can be edited without losing the design.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from docx.document import Document as DocxDocument
from docx.shared import Mm

from tailrd.lang.closings import parse_contact, place_date_line
from tailrd.lang.labels import labels
from tailrd.models.documents import ApplicationOptions, CvContent, CvItem, CvSection, LetterContent
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.profile.views import personal_for_cv
from tailrd.render import docx_kit as k
from tailrd.render.context import Assets, Formatter, contact_view, image_files
from tailrd.render.manifest import Manifest


@dataclass(frozen=True)
class Head:
    """How a section heading looks."""

    mode: str = "rule"  # rule | caps_rule | centered_caps | bar | plain
    color: str = "0F4C4C"
    size: float = 11.0
    rule: str | None = None
    before: float = 5.0  # mm
    after: float = 2.0  # mm
    spacing: float = 0.0  # letter spacing in pt


@dataclass(frozen=True)
class Side:
    """A coloured column next to the main text."""

    width: float
    gap: float
    bg: str
    fg: str
    dim: str
    head: Head
    pad: tuple[float, float, float, float]  # top, right, bottom, left (mm)
    main_pad: tuple[float, float, float, float]
    keys: tuple[str, ...]
    photo_frame: float = 0.0
    full_height: bool = False


@dataclass(frozen=True)
class CvStyle:
    head_kind: str  # left | centered | banner | side
    name_pt: float
    name_color: str
    head: Head
    entry: str  # inline | grid | plain
    main: tuple[str, ...]  # sections after the summary, in the layout's order
    photo: tuple[float, float] = (30.0, 40.0)
    photo_frame: float = 0.0
    contact_sep: str = " \u00b7 "
    all_address: bool = False  # the whole address instead of the last two lines
    muted: str = "444444"
    text: str = "111111"
    date_mm: float = 34.0
    date_gap: float = 6.0
    date_align: str = "left"
    labelled: bool = False  # German style: labelled contact lines, grids for skills and languages
    centered: bool = False  # skills, languages and interests centred
    always_footer: bool = False  # place, date and signature line even without a signature
    banner: tuple[str, str, str] | None = None  # background, name colour, contact colour
    side: Side | None = None
    line: float = 1.3
    entry_after: float = 2.5


_TEAL = Head(color="0F4C4C", size=11.0, before=5.0, after=2.0)
_FLOW = (
    "experience",
    "education",
    "projects",
    "certifications",
    "skills",
    "languages",
    "interests",
)
_SIDE_KEYS = ("photo", "contact", "skills", "languages", "certifications", "interests")

CV_STYLES: dict[str, CvStyle] = {
    "lebenslauf_de": CvStyle(
        "left", 20, "0F4C4C", Head(color="0F4C4C", size=11.0, before=4.0, after=1.5), "grid",
        ("personal", *_FLOW), photo=(35, 45), labelled=True, always_footer=True, entry_after=1.6,
    ),
    "international_en": CvStyle(
        "left", 22, "0F4C4C", _TEAL, "inline",
        ("experience", "education", "skills", "projects", "certifications", "languages", "interests"),
    ),
    "academic_compact": CvStyle(
        "left", 18, "111111", Head("caps_rule", "111111", 10.0, None, 3.5, 1.5, 0.6), "grid",
        ("education", "experience", "projects", "certifications", "skills", "languages", "interests"),
        photo=(24, 32), contact_sep=" | ", muted="333333", date_mm=32, date_gap=4, line=1.25,
        entry_after=1.8,
    ),
    "minimal_centered": CvStyle(
        "centered", 22, "1A1A1A", Head("centered_caps", "333333", 9.5, None, 6.0, 3.0, 1.5), "grid",
        ("experience", "education", "projects", "skills", "certifications", "languages", "interests"),
        photo=(28, 37), contact_sep="   \u00b7   ", text="1A1A1A", date_mm=34, date_gap=5,
        date_align="right", centered=True, line=1.35, entry_after=3.0,
    ),
    "executive_banner": CvStyle(
        "banner", 26, "FFFFFF", Head("bar", "14304F", 11.0, None, 5.0, 2.0), "inline",
        ("experience", "education", "projects", "skills", "certifications", "languages", "interests"),
        photo=(28, 37), photo_frame=1.2, contact_sep="  |  ", banner=("14304F", "FFFFFF", "E6EDF5"),
        muted="333333",
    ),
    "ats_safe": CvStyle(
        "left", 18, "000000", Head("plain", "000000", 12.0, None, 5.0, 2.0), "plain",
        ("experience", "education", "skills", "languages", "projects", "certifications"),
        contact_sep=" | ", all_address=True, muted="000000", text="000000", entry_after=3.0,
    ),
    "dark_sidebar": CvStyle(
        "side", 24, "1F2A3A", Head(color="1F2A3A", size=11.0, before=4.0, after=2.0), "inline",
        ("experience", "education", "projects"), photo=(34, 45), muted="333333",
        side=Side(
            62, 0, "1F2A3A", "FFFFFF", "CFD9E4",
            Head(color="FFFFFF", size=10.5, rule="9FB3C8", before=0.0, after=1.5, spacing=0.3),
            (14, 5, 14, 8), (14, 14, 14, 10), _SIDE_KEYS, photo_frame=0.8, full_height=True,
        ),
    ),
    "modern_two_column": CvStyle(
        "side", 24, "1F3A5F", Head(color="1F3A5F", size=10.5, before=0.0, after=1.5), "inline",
        ("experience", "education", "projects"), photo=(30, 40),
        side=Side(
            54, 8, "EEF2F7", "111111", "444444",
            Head(color="1F3A5F", size=10.5, before=0.0, after=1.5), (4, 4, 4, 4), (0, 0, 0, 0),
            _SIDE_KEYS,
        ),
    ),
}  # fmt: skip
DEFAULT_STYLE = CV_STYLES["international_en"]


class _CvWriter:
    def __init__(
        self, cv: CvContent, profile: Profile, options: ApplicationOptions, manifest: Manifest,
        style: CvStyle, assets: Assets, font: str, size: float, line: float,
    ) -> None:  # fmt: skip
        self.cv, self.profile, self.options, self.m, self.s = cv, profile, options, manifest, style
        self.lang = cv.language
        self.lab = labels(self.lang)
        self.fmt = Formatter(self.lang)
        self.contact = contact_view(profile, cv.language)
        self.size = size
        self.css = line
        self.line = round(size * line, 2)  # exact line height in pt, as the PDF's line-height
        self.by_key: dict[str, CvSection] = {sec.key: sec for sec in cv.sections}
        m = manifest.page.margin_mm
        self.width = 210.0 - m.left - m.right
        self.photo_file, self.sig_file = image_files(
            manifest, options, assets, signature=options.include_signature
        )
        self.doc = k.new_document(
            manifest, font, size, style.text, (m.top, m.right, m.bottom, m.left)
        )

    # -- small pieces ------------------------------------------------------------------------

    def heading(
        self, container: k.Container, text: str, head: Head, *, first: bool = False
    ) -> None:
        center = head.mode == "centered_caps"
        p = k.para(
            container, style="Heading 2", align=k.CENTER if center else None,
            before_mm=0.0 if first else head.before, after_mm=head.after, line=round(head.size * self.css, 2),
            keep_next=True,
        )  # fmt: skip
        rule = head.rule or head.color
        if head.mode == "rule":
            k.run(p, text, bold=True, size=head.size, color=head.color)
            k.border(p, bottom=(rule, 0.5), space_pt=2)
        elif head.mode == "caps_rule":
            k.run(
                p,
                text,
                bold=True,
                size=head.size,
                color=head.color,
                caps=True,
                spacing_pt=head.spacing,
            )
            k.border(p, bottom=(rule, 0.5), space_pt=2)
        elif head.mode == "centered_caps":
            k.run(
                p,
                text,
                bold=True,
                size=head.size,
                color=head.color,
                caps=True,
                spacing_pt=head.spacing,
            )
        elif head.mode == "bar":
            p.paragraph_format.left_indent = Mm(3.0)
            k.run(p, text, bold=True, size=head.size, color=head.color)
            k.border(p, left=(rule, 1.6, 8))
        else:
            k.run(p, text, bold=True, size=head.size, color=head.color)

    @staticmethod
    def label_value(
        p: Any, label: str, value: str, *, size: float | None = None, color: str | None = None
    ) -> None:
        k.run(p, f"{label}:", bold=True, size=size, color=color)
        k.run(p, f" {value}", size=size, color=color)

    def photo(self, w: float, h: float, frame: float = 0.0) -> tuple[bytes, float, float] | None:
        return k.cover_picture(self.photo_file, w, h, frame) if self.photo_file else None

    def signature(self) -> tuple[bytes, float, float] | None:
        return k.contain_picture(self.sig_file, 45, 15) if self.sig_file else None

    def contact_parts(self) -> list[str]:
        c = self.contact
        lines = c.address_lines if self.s.all_address else c.address_lines[-2:]
        parts = [c.email, c.phone, ", ".join(lines) if lines else "", *[u for _, u in c.links]]
        return [p for p in parts if p]

    def name(
        self, container: k.Container, *, color: str, size: float, after: float, caps: bool = False,
        spacing: float = 0.0, align: Any = None, bold: bool = True,
    ) -> None:  # fmt: skip
        p = k.para(
            container, style="Heading 1", align=align, after_mm=after, line=round(size * 1.15, 2)
        )
        k.run(
            p, self.contact.name, bold=bold, size=size, color=color, caps=caps, spacing_pt=spacing
        )

    # -- header ------------------------------------------------------------------------------

    def header(self) -> None:
        kind = self.s.head_kind
        if kind == "banner":
            self._banner()
        elif kind == "centered":
            self._centered_head()
        else:
            self._left_head()

    def _left_head(self) -> None:
        s = self.s
        after = 2.0 if s.labelled else 1.5
        photo = self.photo(*s.photo, s.photo_frame)
        if photo is None:
            self.name(self.doc, color=s.name_color, size=s.name_pt, after=after)
            self._contact_block(self.doc)
            return
        gap = 8.0
        t = k.table(self.doc, [self.width - photo[1] - gap, gap + photo[1]])
        left, right = t.rows[0].cells
        self.name(left, color=s.name_color, size=s.name_pt, after=after)
        self._contact_block(left)
        k.picture(k.para(right, align=k.RIGHT), photo)
        k.finish_cell(left)
        k.finish_cell(right)
        k.spacer(self.doc, 1.0 if s.labelled else 0.0)

    def _contact_block(self, container: k.Container) -> None:
        s, c = self.s, self.contact
        if not s.labelled:
            k.run(
                k.para(container, line=self.line),
                s.contact_sep.join(self.contact_parts()),
                size=9.5,
                color="222222",
            )
            return
        for line in c.address_lines:
            k.run(k.para(container, line=self.line), line, size=9.5, color="222222")
        pairs = [(self.lab["phone"], c.phone), (self.lab["email"], c.email), *c.links]
        for label, value in pairs:
            if value:
                self.label_value(
                    k.para(container, line=self.line), label, value, size=9.5, color="222222"
                )

    def _centered_head(self) -> None:
        s = self.s
        photo = self.photo(*s.photo)
        if photo is not None:
            k.picture(k.para(self.doc, align=k.CENTER, after_mm=4.0), photo)
        self.name(self.doc, color=s.name_color, size=s.name_pt, after=2.0, caps=True, spacing=3.0,
                  align=k.CENTER, bold=False)  # fmt: skip
        p = k.para(self.doc, align=k.CENTER, after_mm=6.0, line=self.line)
        k.run(p, s.contact_sep.join(self.contact_parts()), size=9.5, color="333333")
        k.border(p, bottom=("888888", 0.4), space_pt=8)

    def _banner(self) -> None:
        s = self.s
        if s.banner is None:
            return
        bg, name_color, contact_color = s.banner
        photo = self.photo(*s.photo, s.photo_frame)
        widths = [self.width - photo[1] - 8, photo[1] + 8] if photo else [self.width]
        t = k.table(self.doc, widths)
        cells = t.rows[0].cells
        k.cell_style(cells[0], fill=bg, pad_mm=(8, 0 if photo else 9, 8, 9), valign="center")
        self.name(cells[0], color=name_color, size=s.name_pt, after=2.0)
        k.run(
            k.para(cells[0], line=self.line),
            s.contact_sep.join(self.contact_parts()),
            size=9.5,
            color=contact_color,
        )
        k.finish_cell(cells[0])
        if photo:
            k.cell_style(cells[1], fill=bg, pad_mm=(8, 9, 8, 0), valign="center")
            k.picture(k.para(cells[1], align=k.RIGHT), photo)
            k.finish_cell(cells[1])
        k.spacer(self.doc, 2.0)

    # -- entries -----------------------------------------------------------------------------

    def when(self, key: str, item: CvItem) -> str:
        if key == "certifications":
            return self.fmt.month(item.start)
        return self.fmt.period(item.start, item.end, item.open_end)

    def _text_line(self, container: k.Container, key: str, item: CvItem) -> None:
        if not item.text:
            return
        p = k.para(container, line=self.line)
        if key == "education":
            self.label_value(p, self.lab["grade"], item.text)
        else:
            k.run(p, item.text)

    def _body(self, container: k.Container, key: str, item: CvItem, *, one_line_head: bool) -> None:
        rest = ", ".join(x for x in (item.subtitle, item.location) if x)
        if one_line_head:
            p = k.para(container, line=self.line)
            k.run(p, item.title, bold=True)
            if rest:
                k.run(p, f", {rest}")
        else:
            k.run(k.para(container, line=self.line, keep_next=True), item.title, bold=True)
            if rest:
                k.run(k.para(container, line=self.line), rest, color="222222")
        self._text_line(container, key, item)
        for text in item.bullets:
            k.bullet(container, text, line=self.line, after_mm=0.6)

    def entries(self, key: str) -> None:
        sec = self.by_key.get(key)
        if sec is None or not sec.items:
            return
        s = self.s
        self.heading(self.doc, self.lab[key], s.head)
        if s.entry == "grid":
            self._grid(key, sec.items)
            return
        for item in sec.items:
            if s.entry == "plain":
                self._plain(key, item)
            else:
                self._inline(self.doc, key, item, self.width)
        self._collapse(self.doc)

    def _collapse(self, container: k.Container, gap: float | None = None) -> None:
        """CSS merges the space below the last entry with the space above the next heading; Word adds
        them, so the last entry keeps only what the heading does not already supply."""
        s = self.s
        keep = max(0.0, (s.entry_after if gap is None else gap) - s.head.before)
        container.paragraphs[-1].paragraph_format.space_after = Mm(keep)

    def _inline(self, container: k.Container, key: str, item: CvItem, width: float) -> None:
        p = k.para(container, line=self.line, keep_next=True)
        k.tab_right(p, width)
        k.run(p, item.title, bold=True)
        when = self.when(key, item)
        if when:
            k.run(p, "\t")
            k.run(p, when, color=self.s.muted)
        rest = ", ".join(x for x in (item.subtitle, item.location) if x)
        if rest:
            k.run(k.para(container, line=self.line), rest, color="222222")
        self._text_line(container, key, item)
        for text in item.bullets:
            k.bullet(container, text, line=self.line, after_mm=0.6)
        container.paragraphs[-1].paragraph_format.space_after = Mm(self.s.entry_after)

    def _grid(self, key: str, items: list[CvItem]) -> None:
        s = self.s
        first = s.date_mm + s.date_gap
        t = k.table(self.doc, [first, self.width - first], rows=len(items))
        right = s.date_align == "right"
        for index, (row, item) in enumerate(zip(t.rows, items, strict=True)):
            k.row_style(row)
            date_cell, body = row.cells
            after = (
                s.entry_after if index < len(items) - 1 else max(0.0, s.entry_after - s.head.before)
            )
            k.cell_style(date_cell, pad_mm=(0, s.date_gap if right else 0, after, 0))
            k.cell_style(body, pad_mm=(0, 0, after, 0))
            p = k.para(date_cell, align=k.RIGHT if right else None, line=self.line)
            k.run(p, self.when(key, item), color=s.muted, size=9.5 if right else None)
            self._body(body, key, item, one_line_head=s.head.mode == "caps_rule")
            k.finish_cell(date_cell)
            k.finish_cell(body)

    def _plain(self, key: str, item: CvItem) -> None:
        head = ", ".join(x for x in (item.title, item.subtitle, item.location) if x)
        k.run(k.para(self.doc, line=self.line, keep_next=True), head)
        when = self.when(key, item)
        if when:
            k.run(k.para(self.doc, line=self.line, keep_next=True), when)
        self._text_line(self.doc, key, item)
        for text in item.bullets:
            k.bullet(self.doc, text, line=self.line, after_mm=0.6)
        self.doc.paragraphs[-1].paragraph_format.space_after = Mm(self.s.entry_after)

    # -- other sections ----------------------------------------------------------------------

    def summary(self) -> None:
        if not self.cv.summary:
            return
        s = self.s
        self.heading(self.doc, self.lab["summary"], s.head)
        p = k.para(self.doc, align=k.CENTER if s.centered else None, after_mm=1.5, line=self.line)
        k.run(p, self.cv.summary)

    def _label_grid(self, rows: list[tuple[str, str]], first_mm: float | None = None) -> None:
        """Label in the first column, value in the second; a long label wraps inside its column."""
        first = first_mm or self.s.date_mm + self.s.date_gap
        t = k.table(self.doc, [first, self.width - first], rows=len(rows))
        for index, (row, (label, value)) in enumerate(zip(t.rows, rows, strict=True)):
            after = 1.6 if index < len(rows) - 1 else max(0.0, 1.6 - self.s.head.before)
            for cell in row.cells:
                k.cell_style(cell, pad_mm=(0, 0, after, 0))
            if label:
                k.run(k.para(row.cells[0], line=self.line), f"{label}:", bold=True)
                k.run(k.para(row.cells[1], line=self.line), value)
            else:
                k.run(k.para(row.cells[0].merge(row.cells[1]), line=self.line), value)
            for cell in row.cells:
                k.finish_cell(cell)

    def personal(self) -> None:
        allowed = {f for f in self.options.include_personal if f in self.m.personal_fields_allowed}
        personal = personal_for_cv(self.profile, allowed)
        if not personal or not self.s.labelled:
            return
        self.heading(self.doc, self.lab["personal"], self.s.head)
        self._label_grid([
            (self.lab[key], self.fmt.date(date.fromisoformat(value)) if key == "birth_date" else value)
            for key, value in personal.items()
        ])  # fmt: skip

    def skills(self) -> None:
        sec = self.by_key.get("skills")
        if sec is None:
            return
        s = self.s
        self.heading(self.doc, self.lab["skills"], s.head)
        if s.labelled:
            self._label_grid([(item.title, item.text) for item in sec.items])
            return
        if not s.centered and s.entry != "plain":
            self._label_grid([(item.title, item.text) for item in sec.items], 42.0)
            return
        for item in sec.items:
            p = k.para(
                self.doc, align=k.CENTER if s.centered else None, after_mm=1.0, line=self.line
            )
            if item.title and len(item.title) > 22:  # a long label gets its own line, as in the PDF
                k.run(p, f"{item.title}:", bold=True)
                p.add_run().add_break()
                k.run(p, item.text)
            elif item.title:
                self.label_value(p, item.title, item.text)
            else:
                k.run(p, item.text)

    def languages(self) -> None:
        sec = self.by_key.get("languages")
        if sec is None:
            return
        s = self.s
        self.heading(self.doc, self.lab["languages"], s.head)
        if s.labelled:
            self._label_grid([(item.title, item.text) for item in sec.items])
            return
        sep = "  \u00b7  " if s.centered else ", "
        p = k.para(self.doc, align=k.CENTER if s.centered else None, line=self.line, after_mm=1.0)
        k.run(p, sep.join(f"{i.title} ({i.text})" for i in sec.items))

    def interests(self) -> None:
        sec = self.by_key.get("interests")
        if sec is None or not sec.items:
            return
        self.heading(self.doc, self.lab["interests"], self.s.head)
        p = k.para(self.doc, align=k.CENTER if self.s.centered else None, line=self.line)
        k.run(p, sec.items[0].text)

    def closing(self, container: k.Container) -> None:
        sig = self.signature()
        if sig is None and not self.s.always_footer:
            return
        place = place_date_line(self.options.place, self.options.date, self.lang)
        k.run(k.para(container, before_mm=5.0, line=self.line, keep_next=True), place)
        if sig is not None:
            k.picture(k.para(container, before_mm=1.5, after_mm=0.5, keep_next=True), sig)
        else:
            k.spacer(container, 8.0, keep_next=True)
        k.run(k.para(container, line=self.line), self.profile.contact.full_name, bold=True)

    def flow(self, keys: tuple[str, ...]) -> None:
        for key in keys:
            if key == "personal":
                self.personal()
            elif key == "skills":
                self.skills()
            elif key == "languages":
                self.languages()
            elif key == "interests":
                self.interests()
            else:
                self.entries(key)

    # -- layouts with a coloured side column -------------------------------------------------

    def sidebar(self) -> None:
        s, side = self.s, self.s.side
        if side is None:
            return
        m = self.m.page.margin_mm
        if side.gap:  # the name runs above both columns
            self.name(self.doc, color=s.name_color, size=s.name_pt, after=4.0)
            widths = [side.width, side.gap, self.width - side.width - side.gap]
        else:
            widths = [side.width, self.width - side.width]
        t = k.table(self.doc, widths)
        row = t.rows[0]
        if side.full_height:
            # Word adds the cell padding on top of the row height, so take it off.
            tall = 297 - m.top - m.bottom - side.pad[0] - side.pad[2] - 1.5
            k.row_style(row, height_mm=tall, keep_whole=False)
        side_cell, main_cell = row.cells[0], row.cells[-1]
        k.cell_style(side_cell, fill=side.bg, pad_mm=side.pad)
        k.cell_style(main_cell, pad_mm=side.main_pad)
        self._side_content(side_cell, side)
        if not side.gap:
            self.name(main_cell, color=s.name_color, size=s.name_pt, after=4.0)
        self._main_content(main_cell, widths[-1] - side.main_pad[1] - side.main_pad[3])
        for cell in row.cells:
            k.finish_cell(cell)
        k.spacer(self.doc, 0.0)

    def _side_content(self, cell: k.Container, side: Side) -> None:
        s = self.s
        first = True
        for key in side.keys:
            if key == "photo":
                photo = self.photo(*s.photo, side.photo_frame)
                if photo is not None:
                    k.picture(k.para(cell, after_mm=6.0), photo)
                    first = False
                continue
            if key == "contact":
                self.heading(
                    cell, "Kontakt" if self.lang == "de" else "Contact", side.head, first=first
                )
                c = self.contact
                for text in (c.email, c.phone, *c.address_lines, *[u for _, u in c.links]):
                    if text:
                        k.run(k.para(cell, after_mm=1.5, line=self.line), text, color=side.fg)
                k.spacer(cell, 3.0)
                first = False
                continue
            sec = self.by_key.get(key)
            if sec is None or not sec.items:
                continue
            self.heading(cell, self.lab[key], side.head)
            for item in sec.items:
                self._side_item(cell, key, item, side)
            k.spacer(cell, 3.0)
            first = False

    def _side_item(self, cell: k.Container, key: str, item: CvItem, side: Side) -> None:
        p = k.para(cell, after_mm=1.5, line=self.line)
        if key == "interests":
            k.run(p, item.text, color=side.fg)
        elif key == "skills":
            if item.title:
                k.run(p, item.title, bold=True, color=side.fg)
                p.add_run().add_break()
            k.run(p, item.text, color=side.fg)
        elif key == "languages":
            k.run(p, item.title, color=side.fg)
            p.add_run().add_break()
            k.run(p, item.text, color=side.dim)
        else:  # certifications: name, issuer, month
            k.run(p, item.title, color=side.fg)
            for extra in (item.subtitle, self.fmt.month(item.start) if item.start else ""):
                if extra:
                    p.add_run().add_break()
                    k.run(p, extra, color=side.dim)

    def _main_content(self, cell: k.Container, width: float) -> None:
        s = self.s
        if self.cv.summary:
            self.heading(cell, self.lab["summary"], s.head)
            k.run(k.para(cell, after_mm=1.5, line=self.line), self.cv.summary)
        for key in s.main:
            sec = self.by_key.get(key)
            if sec is None or not sec.items:
                continue
            self.heading(cell, self.lab[key], s.head)
            for item in sec.items:
                self._inline(cell, key, item, width)
            self._collapse(cell)
        self.closing(cell)

    # -- the whole document ------------------------------------------------------------------

    def build(self) -> DocxDocument:
        if self.s.head_kind == "side":
            self.sidebar()
            return self.doc
        self.header()
        self.summary()
        self.flow(self.s.main)
        self.closing(self.doc)
        return self.doc


def cv_to_docx(
    cv: CvContent,
    profile: Profile,
    options: ApplicationOptions,
    manifest: Manifest,
    font_pt: float | None = None,
    assets: Assets | None = None,
    line_spacing: float | None = None,
    gap_mm: float = 0.0,
) -> bytes:
    """The CV as a Word file in the chosen layout, with photo and signature when the PDF has them."""
    style = CV_STYLES.get(manifest.id, DEFAULT_STYLE)
    if gap_mm:  # the extra air the PDF got to use the page
        style = replace(
            style,
            head=replace(style.head, before=style.head.before + gap_mm),
            entry_after=style.entry_after + 0.6 * gap_mm,
        )
    font = k.active_font(manifest, options.font_family)
    writer = _CvWriter(
        cv, profile, options, manifest, style, assets or Assets(), font,
        font_pt or manifest.font.size_pt, line_spacing or style.line,
    )  # fmt: skip
    return k.embed_fonts(k.to_bytes(writer.build()), font)


# ---- cover letter ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LetterStyle:
    kind: str  # block | head | minimal
    line: float
    accent: str = "111111"
    muted: str = "333333"
    para_after: float = 2.1  # mm, 6 pt
    text: str = "111111"


LETTER_STYLES: dict[str, LetterStyle] = {
    "din5008_de": LetterStyle("block", 1.25),
    "standard_en": LetterStyle("block", 1.25),
    "modern_letter": LetterStyle("head", 1.3, accent="14304F"),
    "minimal_letter": LetterStyle("minimal", 1.4, muted="444444", para_after=2.5, text="1A1A1A"),
}


def letter_to_docx(
    letter: LetterContent,
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    manifest: Manifest,
    font_pt: float | None = None,
    assets: Assets | None = None,
    line_spacing: float | None = None,
) -> bytes:
    """The cover letter as a Word file in the chosen layout, with the signature when the PDF has one."""
    st = LETTER_STYLES.get(manifest.id, LETTER_STYLES["standard_en"])
    lab = labels(letter.language)
    contact = contact_view(profile, letter.language)
    m = manifest.page.margin_mm
    width = 210.0 - m.left - m.right
    font = k.active_font(manifest, options.font_family)
    doc = k.new_document(manifest, font, font_pt or manifest.font.size_pt, st.text,
                         (m.top, m.right, m.bottom, m.left))  # fmt: skip
    line = round((font_pt or manifest.font.size_pt) * (line_spacing or st.line), 2)
    if manifest.fold_marks:
        k.fold_marks(doc, [(105, 5), (148.5, 8), (210, 5)])
    use_sig = (
        options.include_signature if options.letter_signature is None else options.letter_signature
    )
    _, sig_file = image_files(manifest, options, assets or Assets(), signature=use_sig)

    recipient = [jd.company]
    named = parse_contact(jd.contact_person) if jd.contact_person else None
    if named and named.last:
        recipient.append(" ".join(p for p in (named.form, named.full) if p))
    place = place_date_line(options.place, options.date, letter.language)

    def lines(container: k.Container, texts: list[str], *, size_pt: float | None = None,
              color: str | None = None, align: Any = None, bold_first: bool = False) -> None:  # fmt: skip
        for i, text in enumerate(t for t in texts if t):
            k.run(k.para(container, align=align, line=round(size_pt * 1.3, 2) if size_pt else line), text,
                  bold=bold_first and i == 0, size=size_pt, color=color)  # fmt: skip

    def recipient_and_date(right_mm: float, color: str | None = None) -> None:
        t = k.table(doc, [width - right_mm, right_mm])
        left, right = t.rows[0].cells
        lines(left, recipient)
        k.run(k.para(right, align=k.RIGHT, line=line), place, color=color)
        k.finish_cell(left)
        k.finish_cell(right)

    if st.kind == "block":
        lines(doc, [contact.name, *contact.address_lines, contact.phone, contact.email],
              size_pt=9.5, bold_first=True)  # fmt: skip
        k.spacer(doc, 10.0 if manifest.id == "standard_en" else 8.0)
        recipient_and_date(50)
        k.spacer(doc, 10.0)
    elif st.kind == "head":
        t = k.table(doc, [width * 0.5, width * 0.5])
        left, right = t.rows[0].cells
        for cell in (left, right):
            k.cell_style(cell, bottom_rule=(st.accent, 3.4), pad_mm=(0, 0, 4, 0), valign="bottom")
        k.run(k.para(left, line=23.0), contact.name, bold=True, size=20, color=st.accent)
        lines(right, [*contact.address_lines, contact.phone, contact.email], size_pt=9.5,
              color="333333", align=k.RIGHT)  # fmt: skip
        k.finish_cell(left)
        k.finish_cell(right)
        k.spacer(doc, 10.0)
        recipient_and_date(60, "333333")
        k.spacer(doc, 9.0)
    else:
        parts = [contact.name, ", ".join(contact.address_lines), contact.phone, contact.email]
        p = k.para(doc, align=k.CENTER, after_mm=12.0, line=line)
        k.run(p, "  \u00b7  ".join(x for x in parts if x), size=9, color="444444")
        k.border(p, bottom=("999999", 0.4), space_pt=8)
        k.run(k.para(doc, align=k.RIGHT, after_mm=8.0, line=line), place, color="444444")
        lines(doc, recipient)
        k.spacer(doc, 12.0)

    after = st.para_after
    k.run(k.para(doc, after_mm=after * 1.4, line=line, keep_next=True), letter.subject, bold=True,
          color=st.accent if st.kind == "head" else None)  # fmt: skip
    k.run(k.para(doc, after_mm=after, line=line, keep_next=True), letter.salutation)
    for text in letter.paragraphs:
        k.run(k.para(doc, after_mm=after, line=line, keep_together=False), text)
    k.run(k.para(doc, before_mm=2.8, line=line, keep_next=True), letter.closing)
    if sig_file is not None:
        k.picture(k.para(doc, before_mm=2.0, after_mm=0.5, keep_next=True),
                  k.contain_picture(sig_file, 45, 15))  # fmt: skip
    else:
        k.spacer(doc, 10.0, keep_next=True)
    k.run(k.para(doc, line=line), profile.contact.full_name)
    if options.start_date:
        k.run(
            k.para(doc, before_mm=3.5, line=line),
            f"{lab['start_date']}: {options.start_date}",
            size=9.5,
        )
    if options.attachments:
        k.run(k.para(doc, before_mm=3.5, line=line), f"{lab['enclosures']}: {', '.join(options.attachments)}",
              size=9.5, color=st.muted if st.kind == "minimal" else None)  # fmt: skip
    return k.embed_fonts(k.to_bytes(doc), font)
