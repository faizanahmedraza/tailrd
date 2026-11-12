import io
import re
import uuid
import zipfile

from docx import Document
from fontTools.ttLib import TTFont

from tailrd.render import docx_kit as k
from tailrd.render.engine import TemplateRegistry


def _plain_docx() -> bytes:
    manifest = TemplateRegistry().get("cv", "international_en").manifest
    doc = k.new_document(manifest, "Source Sans 3", 10, "111111", (18, 18, 18, 18))
    k.run(k.para(doc), "Grüße aus München", bold=True)
    return k.to_bytes(doc)


def _family(data: bytes) -> tuple[str, str]:
    names = {
        n.nameID: n.toUnicode() for n in TTFont(io.BytesIO(data))["name"].names if n.platformID == 3
    }
    return names[1], names[2]


def test_embedded_fonts_carry_the_names_word_looks_up() -> None:
    for style in ("Regular", "Bold", "Italic"):
        path = next(
            str(f.path)
            for f in k.document_faces("Source Sans 3")
            if (f.weight, f.style)
            == {"Regular": (400, "normal"), "Bold": (700, "normal"), "Italic": (400, "italic")}[
                style
            ]
        )
        assert _family(k._embeddable(path, "Source Sans 3", style)) == ("Source Sans 3", style)


def test_the_docx_embeds_obfuscated_fonts_that_load_again() -> None:
    blob = k.embed_fonts(_plain_docx(), "Source Sans 3")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        table = z.read("word/fontTable.xml").decode("utf-8")
        keys = re.findall(r'w:fontKey="\{([0-9A-F-]+)\}"', table)
        assert len(keys) == 3 and 'w:name="Source Sans 3"' in table
        assert "embedTrueTypeFonts" in z.read("word/settings.xml").decode("utf-8")
        raw = z.read("word/fonts/font1.odttf")
    assert raw[:4] != b"\x00\x01\x00\x00"  # scrambled until the key is applied
    key = bytes.fromhex(uuid.UUID(keys[0]).hex)[::-1]
    clear = bytes(b ^ key[i % 16] for i, b in enumerate(raw[:32])) + raw[32:]
    assert _family(clear) == ("Source Sans 3", "Regular")
    assert (
        Document(io.BytesIO(blob)).paragraphs[0].text == "Grüße aus München"
    )  # still a valid file


def test_a_font_that_is_not_bundled_is_left_out() -> None:
    plain = _plain_docx()
    assert k.embed_fonts(plain, "Comic Sans") == plain
