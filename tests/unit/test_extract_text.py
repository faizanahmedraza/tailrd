import io
from pathlib import Path

import pypdf
import pytest
from docx import Document

from helpers import make_pdf
from tailrd.errors import UnparseableDocumentError, UnsupportedFileError
from tailrd.profile.extract_text import extract_text

FIXTURES = Path(__file__).parent.parent / "fixtures"
LIMIT = 10 * 1024 * 1024
CV_LINES = [
    "Lena Müller",
    "Softwareentwicklerin in München, Straße 5, Größe und Ärger",
    "Berufserfahrung: Entwicklung von Schnittstellen seit 2019",
]


def test_txt_utf8_and_cp1252() -> None:
    assert "Müller" in extract_text(
        "Müller und Söhne und noch mehr Text hier ok".encode(), "a.txt", max_bytes=LIMIT
    )
    assert "Müller" in extract_text(
        "Müller und Söhne und noch mehr Text hier ok".encode("cp1252"), "a.txt", max_bytes=LIMIT
    )


def test_pdf_with_umlauts() -> None:
    text = extract_text(make_pdf(CV_LINES), "cv.pdf", max_bytes=LIMIT)
    assert "Müller" in text and "Straße" in text and "Größe" in text and "Ärger" in text


def test_docx_paragraphs_and_tables() -> None:
    doc = Document()
    doc.add_paragraph("Alex Morgan, Data Analyst with experience in retail analytics")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Python"
    table.rows[0].cells[1].text = "SQL"
    buf = io.BytesIO()
    doc.save(buf)
    text = extract_text(buf.getvalue(), "cv.docx", max_bytes=LIMIT)
    assert "Alex Morgan" in text and "Python" in text


def test_wrong_type_rejected() -> None:
    with pytest.raises(UnsupportedFileError):
        extract_text(b"x" * 100, "cv.exe", max_bytes=LIMIT)


def test_size_limit() -> None:
    with pytest.raises(UnsupportedFileError, match="larger"):
        extract_text(b"a" * 20, "cv.txt", max_bytes=10)


def test_fake_pdf_rejected() -> None:
    with pytest.raises(UnsupportedFileError, match="not a PDF"):
        extract_text(b"hello" * 20, "cv.pdf", max_bytes=LIMIT)


def test_encrypted_pdf_gives_paste_hint() -> None:
    reader = pypdf.PdfReader(io.BytesIO(make_pdf(CV_LINES)))
    writer = pypdf.PdfWriter()
    writer.append(reader)
    writer.encrypt("secret")
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(UnparseableDocumentError, match="paste"):
        extract_text(buf.getvalue(), "cv.pdf", max_bytes=LIMIT)


def test_pdf_without_text_layer() -> None:
    with pytest.raises(UnparseableDocumentError, match="scan"):
        extract_text(make_pdf([""]), "scan.pdf", max_bytes=LIMIT)


def test_corrupt_pdf() -> None:
    with pytest.raises(UnparseableDocumentError):
        extract_text(b"%PDF-1.4 garbage garbage garbage", "cv.pdf", max_bytes=LIMIT)


def test_fixture_txt_files_extract() -> None:
    for name in ("cv_en.txt", "cv_de.txt"):
        assert len(extract_text((FIXTURES / name).read_bytes(), name, max_bytes=LIMIT)) > 500
