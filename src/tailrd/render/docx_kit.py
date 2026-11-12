"""Low-level helpers for building Word files: fonts, paragraphs, tables, pictures, font embedding."""

from __future__ import annotations

import io
import re
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Mm, Pt, RGBColor
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from fontTools import subset
from fontTools.ttLib import TTFont
from PIL import Image

from tailrd.render.fonts import FontFace, document_faces
from tailrd.render.manifest import Manifest

Container = DocxDocument | _Cell
LEFT, CENTER, RIGHT = WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT
PX_PER_MM = 200 / 25.4  # pictures are stored at 200 dpi, plenty for print and small files

_PPR_AFTER_BDR = (
    "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
    "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd",
    "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents",
    "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
    "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
)  # fmt: skip
_RPR_AFTER_SPACING = (
    "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr",
    "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout",
    "w:specVanish", "w:oMath",
)  # fmt: skip


def active_font(manifest: Manifest, requested: str | None) -> str:
    """The font a document uses: the one asked for when it is bundled, else the layout's own."""
    for name in (requested, manifest.font.family):
        if name:
            try:
                document_faces(name)
            except KeyError:
                continue
            return name
    return manifest.font.family


def _set_rfonts(element: object, name: str) -> None:
    rpr = element.get_or_add_rPr()  # type: ignore[attr-defined]
    fonts = rpr.get_or_add_rFonts()
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if fonts.get(qn(attr)) is not None:
            del fonts.attrib[qn(attr)]
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(attr), name)


def new_document(
    manifest: Manifest, font: str, size_pt: float, color: str, margins_mm: tuple[float, ...]
) -> DocxDocument:
    """A blank A4 document with the layout's margins and a clean set of styles."""
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    top, right, bottom, left = margins_mm
    section.top_margin, section.right_margin = Mm(top), Mm(right)
    section.bottom_margin, section.left_margin = Mm(bottom), Mm(left)
    section.header_distance = section.footer_distance = Mm(0)
    styles = doc.styles
    for name in ("Normal", "Heading 1", "Heading 2", "List Bullet", "Title"):
        style = styles[name]
        style.font.name = font
        _set_rfonts(style.element, font)
        style.font.size = Pt(size_pt)
        style.font.bold = False
        style.font.italic = False
        style.font.color.rgb = RGBColor.from_string(color)
        pf = style.paragraph_format
        pf.space_before = pf.space_after = Pt(0)
        pf.line_spacing = 1.0
    styles["Heading 1"].paragraph_format.keep_with_next = True
    _modern_mode(doc)
    return doc


def _modern_mode(doc: DocxDocument) -> None:
    """Word 2013+ layout rules: a table's edge sits on the page margin, whatever its cell padding."""
    settings = doc.settings.element
    compat = settings.find(qn("w:compat"))
    if compat is None:
        compat = OxmlElement("w:compat")
        settings.append(compat)
    for existing in compat.findall(qn("w:compatSetting")):
        if existing.get(qn("w:name")) == "compatibilityMode":
            compat.remove(existing)
    setting = OxmlElement("w:compatSetting")
    setting.set(qn("w:name"), "compatibilityMode")
    setting.set(qn("w:uri"), "http://schemas.microsoft.com/office/word")
    setting.set(qn("w:val"), "15")
    compat.append(setting)


def para(
    container: Container,
    *,
    style: str | None = None,
    align: WD_ALIGN_PARAGRAPH | None = None,
    before_mm: float = 0.0,
    after_mm: float = 0.0,
    line: float | None = None,
    keep_next: bool = False,
    keep_together: bool = True,
    left_mm: float = 0.0,
    hanging_mm: float = 0.0,
) -> Paragraph:
    p = container.add_paragraph(style=style)
    pf = p.paragraph_format
    pf.space_before, pf.space_after = Mm(before_mm), Mm(after_mm)
    if line is not None:
        pf.line_spacing = Pt(line)  # exact height in points
    pf.keep_with_next = keep_next
    pf.keep_together = keep_together
    if align is not None:
        pf.alignment = align
    if left_mm or hanging_mm:
        pf.left_indent = Mm(left_mm)
        pf.first_line_indent = Mm(-hanging_mm)
    return p


def fold_marks(doc: DocxDocument, marks: list[tuple[float, float]]) -> None:
    """Short rules at the left page edge (position from the top, length in mm), as on a DIN 5008 letter."""
    header = doc.sections[0].header
    header.is_linked_to_previous = False
    p = header.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(1)
    lines = "".join(
        f'<v:line xmlns:v="urn:schemas-microsoft-com:vml" from="0,{top}mm" to="{length}mm,{top}mm" '
        'strokecolor="#444444" strokeweight=".3pt" '
        'style="position:absolute;z-index:-1;mso-position-horizontal-relative:page;'
        'mso-position-vertical-relative:page"/>'
        for top, length in marks
    )
    run_xml = parse_xml(f"<w:r {nsdecls('w')}><w:pict>{lines}</w:pict></w:r>")
    p._p.append(run_xml)


def spacer(container: Container, mm: float, *, keep_next: bool = False) -> Paragraph:
    """An empty paragraph one point high plus `mm` of space below: a clean vertical gap."""
    return para(container, after_mm=mm, line=1.0, keep_next=keep_next)


def run(
    p: Paragraph,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    size: float | None = None,
    color: str | None = None,
    caps: bool = False,
    spacing_pt: float = 0.0,
    font: str | None = None,
) -> None:
    r = p.add_run(re.sub(r" {2,}", " ", text))
    r.bold = bold or None
    r.italic = italic or None
    if size is not None:
        r.font.size = Pt(size)
    if color is not None:
        r.font.color.rgb = RGBColor.from_string(color)
    if caps:
        r.font.all_caps = True
    if font:
        r.font.name = font
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font)
    if spacing_pt:
        rpr = r._element.get_or_add_rPr()
        el = OxmlElement("w:spacing")
        el.set(qn("w:val"), str(round(spacing_pt * 20)))
        rpr.insert_element_before(el, *_RPR_AFTER_SPACING)


def tab_right(p: Paragraph, at_mm: float) -> None:
    p.paragraph_format.tab_stops.add_tab_stop(Mm(at_mm), WD_TAB_ALIGNMENT.RIGHT)


def border(
    p: Paragraph,
    *,
    bottom: tuple[str, float] | None = None,
    left: tuple[str, float, float] | None = None,
    space_pt: float = 1.0,
) -> None:
    """A rule under the paragraph (colour, width in pt) and/or a bar at its left (colour, width in mm, gap pt)."""
    ppr = p._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    if left is not None:
        el = OxmlElement("w:left")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(max(2, round(left[1] / 25.4 * 72 * 8))))
        el.set(qn("w:space"), str(round(left[2])))
        el.set(qn("w:color"), left[0])
        bdr.append(el)
    if bottom is not None:
        el = OxmlElement("w:bottom")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(max(2, round(bottom[1] * 8))))
        el.set(qn("w:space"), str(round(space_pt)))
        el.set(qn("w:color"), bottom[0])
        bdr.append(el)
    ppr.insert_element_before(bdr, *_PPR_AFTER_BDR)


def bullet(
    container: Container,
    text: str,
    *,
    line: float | None,
    after_mm: float,
    size: float | None = None,
) -> Paragraph:
    p = para(
        container, style="List Bullet", after_mm=after_mm, line=line, left_mm=4.2, hanging_mm=3.4
    )
    run(p, text, size=size)
    return p


# ---- tables ---------------------------------------------------------------------------------


def _insert(parent: object, child: object, *successors: str) -> None:
    parent.insert_element_before(child, *successors)  # type: ignore[attr-defined]


def table(container: Container, widths_mm: list[float], *, rows: int = 1) -> Table:
    """A borderless fixed-width table with no cell padding; cells carry their own padding."""
    t = container.add_table(rows=rows, cols=len(widths_mm))
    t.autofit = False
    tbl_pr = t._tbl.tblPr
    total = OxmlElement("w:tblW")
    total.set(qn("w:w"), str(round(sum(widths_mm) / 25.4 * 1440)))
    total.set(qn("w:type"), "dxa")
    for old in tbl_pr.findall(qn("w:tblW")):
        tbl_pr.remove(old)
    _insert(tbl_pr, total, "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd",
            "w:tblLayout", "w:tblCellMar", "w:tblLook")  # fmt: skip
    mar = OxmlElement("w:tblCellMar")
    for side in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), "0")
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    _insert(tbl_pr, mar, "w:tblLook", "w:tblCaption", "w:tblDescription")
    grid = t._tbl.tblGrid
    for col, width in zip(grid.findall(qn("w:gridCol")), widths_mm, strict=True):
        col.set(qn("w:w"), str(round(width / 25.4 * 1440)))
    for row in t.rows:
        for cell, width in zip(row.cells, widths_mm, strict=True):
            cell.width = Mm(width)
    return t


def cell_style(
    cell: _Cell,
    *,
    fill: str | None = None,
    pad_mm: tuple[float, float, float, float] | None = None,  # top, right, bottom, left
    bottom_rule: tuple[str, float] | None = None,  # colour, pt
    valign: str | None = None,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    after_borders = (
        "w:shd",
        "w:noWrap",
        "w:tcMar",
        "w:textDirection",
        "w:tcFitText",
        "w:vAlign",
        "w:hideMark",
    )
    if bottom_rule is not None:
        borders = OxmlElement("w:tcBorders")
        el = OxmlElement("w:bottom")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(max(2, round(bottom_rule[1] * 8))))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), bottom_rule[0])
        borders.append(el)
        _insert(tc_pr, borders, *after_borders)
    if fill is not None:
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        _insert(tc_pr, shd, *after_borders[1:])
    if pad_mm is not None:
        mar = OxmlElement("w:tcMar")
        for side, value in zip(
            ("top", "left", "bottom", "right"),
            (pad_mm[0], pad_mm[3], pad_mm[2], pad_mm[1]),
            strict=True,
        ):
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:w"), str(round(value / 25.4 * 1440)))
            el.set(qn("w:type"), "dxa")
            mar.append(el)
        _insert(tc_pr, mar, *after_borders[3:])
    if valign is not None:
        v = OxmlElement("w:vAlign")
        v.set(qn("w:val"), valign)
        _insert(tc_pr, v, "w:hideMark")


def row_style(row: object, *, height_mm: float | None = None, keep_whole: bool = True) -> None:
    if height_mm is not None:
        row.height = Mm(height_mm)  # type: ignore[attr-defined]
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST  # type: ignore[attr-defined]
    if keep_whole:
        tr_pr = row._tr.get_or_add_trPr()  # type: ignore[attr-defined]
        el = OxmlElement("w:cantSplit")
        _insert(tr_pr, el, "w:trHeight", "w:tblHeader", "w:tblCellSpacing", "w:jc", "w:hidden")


def finish_cell(cell: _Cell) -> None:
    """A new cell starts with an empty paragraph; drop it when real content followed."""
    paragraphs = cell.paragraphs
    first = paragraphs[0]
    if len(paragraphs) > 1 and not first.text and not first._p.findall(qn("w:r")):
        first._p.getparent().remove(first._p)


# ---- pictures -------------------------------------------------------------------------------


def _open(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.copy()


def cover_picture(
    path: Path, w_mm: float, h_mm: float, frame_mm: float = 0.0
) -> tuple[bytes, float, float]:
    """Photo cropped to fill the box (like the PDF's object-fit: cover), with an optional white frame."""
    im = _open(path).convert("RGB")
    want = w_mm / h_mm
    iw, ih = im.size
    if iw / ih > want:
        new_w = round(ih * want)
        im = im.crop(((iw - new_w) // 2, 0, (iw - new_w) // 2 + new_w, ih))
    else:
        new_h = round(iw / want)
        im = im.crop((0, (ih - new_h) // 2, iw, (ih - new_h) // 2 + new_h))
    im = im.resize((round(w_mm * PX_PER_MM), round(h_mm * PX_PER_MM)), Image.Resampling.LANCZOS)
    if frame_mm:
        pad = round(frame_mm * PX_PER_MM)
        framed = Image.new("RGB", (im.width + 2 * pad, im.height + 2 * pad), (255, 255, 255))
        framed.paste(im, (pad, pad))
        im = framed
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90)
    return out.getvalue(), w_mm + 2 * frame_mm, h_mm + 2 * frame_mm


def contain_picture(path: Path, box_w_mm: float, box_h_mm: float) -> tuple[bytes, float, float]:
    """Signature scaled to sit inside the box, keeping its shape and transparency."""
    im = _open(path)
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA")
    ratio = im.width / im.height
    if ratio >= box_w_mm / box_h_mm:
        w, h = box_w_mm, box_w_mm / ratio
    else:
        w, h = box_h_mm * ratio, box_h_mm
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue(), w, h


def picture(p: Paragraph, data: tuple[bytes, float, float]) -> None:
    blob, w, h = data
    p.add_run().add_picture(io.BytesIO(blob), width=Mm(w), height=Mm(h))


# ---- font embedding -------------------------------------------------------------------------

_FONT_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
_FONT_TYPE = "application/vnd.openxmlformats-officedocument.obfuscatedFont"


def _obfuscate(data: bytes, guid: uuid.UUID) -> bytes:
    key = bytes.fromhex(guid.hex)[::-1]
    head = bytes(b ^ key[i % 16] for i, b in enumerate(data[:32]))
    return head + data[32:]


# Latin letters, punctuation, currency and arrows: enough to edit a CV in Word, small enough to embed.
_KEEP = (
    list(range(0x20, 0x7F)) + list(range(0xA0, 0x180)) + list(range(0x2010, 0x2028))
    + list(range(0x2030, 0x203B)) + [0x20AC, 0x2122, 0x2190, 0x2191, 0x2192, 0x2193, 0x2212, 0x2022]
)  # fmt: skip
_STYLE = {"embedRegular": "Regular", "embedBold": "Bold", "embedItalic": "Italic"}


@lru_cache(maxsize=32)
def _embeddable(path: str, family: str, style: str) -> bytes:
    """A copy of the font whose internal names match the family Word is told to use."""
    font = TTFont(path)
    options = subset.Options()
    options.layout_features = ["*"]
    options.name_IDs = ["*"]
    options.name_languages = ["*"]
    options.notdef_outline = True
    options.hinting = False
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=_KEEP)
    subsetter.subset(font)
    full = family if style == "Regular" else f"{family} {style}"
    names = font["name"]
    names.names = [n for n in names.names if n.nameID not in (1, 2, 3, 4, 6, 16, 17, 21, 22, 25)]
    for name_id, value in (
        (1, family), (2, style), (3, f"{full};embedded"), (4, full),
        (6, f"{family.replace(' ', '')}-{style}"),
    ):  # fmt: skip
        names.setName(value, name_id, 3, 1, 0x409)
        names.setName(value, name_id, 1, 0, 0)
    os2, head = font["OS/2"], font["head"]
    bold, italic = style == "Bold", style == "Italic"
    os2.usWeightClass = 700 if bold else 400
    os2.fsSelection = (os2.fsSelection & ~0x61) | (0x20 if bold else 0) | (0x01 if italic else 0)
    if not bold and not italic:
        os2.fsSelection |= 0x40
    head.macStyle = (1 if bold else 0) | (2 if italic else 0)
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


def embed_fonts(docx_bytes: bytes, family: str) -> bytes:
    """Put the font files inside the .docx so Word shows the same typeface without installing it."""
    try:
        faces = document_faces(family)
    except KeyError:
        return docx_bytes
    picks = {
        "embedRegular": (400, "normal"),
        "embedBold": (700, "normal"),
        "embedItalic": (400, "italic"),
    }
    chosen: dict[str, FontFace] = {}
    for slot, wanted in picks.items():
        face = next((f for f in faces if (f.weight, f.style) == wanted), None)
        if face is not None:
            chosen[slot] = face
    if not chosen:
        return docx_bytes
    src = zipfile.ZipFile(io.BytesIO(docx_bytes))
    out = io.BytesIO()
    entries: list[str] = []
    rels: list[str] = []
    blobs: dict[str, bytes] = {}
    for n, (slot, face) in enumerate(chosen.items(), start=1):
        guid = uuid.uuid4()
        blobs[f"word/fonts/font{n}.odttf"] = _obfuscate(
            _embeddable(str(face.path), family, _STYLE[slot]), guid
        )
        rels.append(f'<Relationship Id="rIdF{n}" Type="{_FONT_REL}" Target="fonts/font{n}.odttf"/>')
        entries.append(f'<w:{slot} r:id="rIdF{n}" w:fontKey="{{{str(guid).upper()}}}"/>')
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "[Content_Types].xml":
                text = data.decode("utf-8")
                if 'Extension="odttf"' not in text:
                    text = text.replace(
                        "<Default ",
                        f'<Default Extension="odttf" ContentType="{_FONT_TYPE}"/><Default ',
                        1,
                    )
                data = text.encode("utf-8")
            elif item.filename == "word/fontTable.xml":
                data = _font_table(data.decode("utf-8"), family, entries).encode("utf-8")
            elif item.filename == "word/settings.xml":
                text = data.decode("utf-8")
                if "embedTrueTypeFonts" not in text:
                    text = re.sub(
                        r"<w:(embedSystemFonts|saveSubsetFonts|proofState|defaultTabStop|characterSpacingControl|compat|themeFontLang|clrSchemeMapping|decimalSymbol|listSeparator)\b",
                        r"<w:embedTrueTypeFonts/><w:\1",
                        text,
                        count=1,
                    )
                data = text.encode("utf-8")
            dst.writestr(item, data)
        dst.writestr(
            "word/_rels/fontTable.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels)
            + "</Relationships>",
        )
        for name, blob in blobs.items():
            dst.writestr(name, blob)
    return out.getvalue()


def _font_table(xml: str, family: str, entries: list[str]) -> str:
    if "xmlns:r=" not in xml.split(">", 2)[1] and "xmlns:r=" not in xml[:600]:
        xml = xml.replace(
            "<w:fonts ",
            '<w:fonts xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ',
            1,
        )
    block = f'<w:font w:name="{family}"><w:charset w:val="00"/><w:family w:val="swiss"/><w:pitch w:val="variable"/>{"".join(entries)}</w:font>'
    return xml.replace("</w:fonts>", block + "</w:fonts>", 1)


def to_bytes(doc: DocxDocument) -> bytes:
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
