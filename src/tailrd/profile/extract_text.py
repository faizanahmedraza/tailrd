"""CV upload to plain text: PDF, DOCX, TXT, or pasted text."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pdfplumber
import pypdf
from docx import Document
from pdfminer.pdfparser import PDFSyntaxError

from tailrd.errors import UnparseableDocumentError, UnsupportedFileError
from tailrd.profile.ocr import ocr_pdf

ALLOWED_SUFFIXES = {".pdf", ".docx", ".txt"}
MAX_DOCX_UNCOMPRESSED = 50 * 1024 * 1024
MAX_PDF_PAGES = 30
MIN_TEXT_CHARS = 40

_PASTE_HINT = "You can paste the text of your CV instead."


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _decode_txt(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _pdf_text(data: bytes, ocr: bool = False) -> str:
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnparseableDocumentError(
                f"This PDF is password protected. Remove the protection or {_PASTE_HINT}"
            )
        if len(reader.pages) > MAX_PDF_PAGES:
            raise UnparseableDocumentError(
                f"This PDF has more than {MAX_PDF_PAGES} pages, which is too long for a CV."
            )
    except pypdf.errors.PyPdfError as exc:
        raise UnparseableDocumentError(
            f"This PDF could not be read. {_PASTE_HINT}", detail=str(exc)
        ) from exc

    text = ""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n\n".join(page.extract_text() or "" for page in pdf.pages)
    except (PDFSyntaxError, ValueError, OSError):
        text = ""
    if len(text.strip()) < MIN_TEXT_CHARS:
        text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
    if len(text.strip()) < MIN_TEXT_CHARS and ocr:
        text = ocr_pdf(data)
    if len(text.strip()) < MIN_TEXT_CHARS:
        raise UnparseableDocumentError(
            f"No text found in this PDF. It may be a scan or an image. {_PASTE_HINT}"
            + ("" if ocr else " Or turn on OCR (it runs on this computer and needs Tesseract).")
        )
    return text


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_DOCX_UNCOMPRESSED:
                raise UnparseableDocumentError("This DOCX file is unreasonably large.")
            if "word/document.xml" not in zf.namelist():
                raise UnparseableDocumentError(f"This is not a valid DOCX file. {_PASTE_HINT}")
        doc = Document(io.BytesIO(data))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise UnparseableDocumentError(
            f"This DOCX file could not be read. {_PASTE_HINT}", detail=str(exc)
        ) from exc

    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append("  ".join(cells))
    text = "\n".join(lines)
    if len(text.strip()) < MIN_TEXT_CHARS:
        raise UnparseableDocumentError(f"No text found in this DOCX file. {_PASTE_HINT}")
    return text


def extract_text(data: bytes, filename: str, *, max_bytes: int, ocr: bool = False) -> str:
    """Validate by extension, size, and magic bytes, then return normalised text.

    ocr=True reads scanned PDFs locally with Tesseract when they have no text layer."""
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise UnsupportedFileError("Please upload a PDF, DOCX, or TXT file, or paste the text.")
    if len(data) > max_bytes:
        raise UnsupportedFileError(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    if not data:
        raise UnsupportedFileError("The file is empty.")

    if suffix == ".pdf":
        if not data.lstrip().startswith(b"%PDF"):
            raise UnsupportedFileError("This file is named .pdf but is not a PDF.")
        text = _pdf_text(data, ocr)
    elif suffix == ".docx":
        if not data.startswith(b"PK"):
            raise UnsupportedFileError("This file is named .docx but is not a DOCX.")
        text = _docx_text(data)
    else:
        if b"\x00" in data[:1024]:
            raise UnsupportedFileError("This file is named .txt but looks binary.")
        text = _decode_txt(data)
    return normalize_text(text)
