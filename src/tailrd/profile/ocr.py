"""Optional OCR for scanned CVs. Opt-in and local: pages are read by Tesseract on this computer."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import pypdfium2 as pdfium

from tailrd.errors import UnparseableDocumentError

MAX_OCR_PAGES = 6
OCR_LANGS = "deu+eng"
PAGE_SCALE = 2.5  # about 180 dpi, enough for normal CV text

PageReader = Callable[[bytes, str], str]  # PNG bytes and Tesseract languages to text


# The Windows installer does not add itself to PATH.
WINDOWS_EXE = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")


def _find_exe() -> str | None:
    return shutil.which("tesseract") or (str(WINDOWS_EXE) if WINDOWS_EXE.is_file() else None)


def ocr_available() -> bool:
    return _find_exe() is not None


def _tesseract(png: bytes, langs: str) -> str:
    exe = _find_exe()
    if exe is None:
        raise UnparseableDocumentError(
            "OCR needs Tesseract on this computer, and it was not found. Install Tesseract "
            "(with the German and English language data) or paste the text of your CV."
        )
    with tempfile.TemporaryDirectory() as folder:
        image = Path(folder) / "page.png"
        image.write_bytes(png)
        proc = subprocess.run(  # noqa: S603 - fixed arguments, a path we created
            [exe, str(image), "stdout", "-l", langs],
            capture_output=True,
            timeout=120,
            check=False,
        )
    if proc.returncode != 0:
        raise UnparseableDocumentError(
            "Tesseract could not read the scan. Check that its German and English language "
            "data are installed, or paste the text of your CV.",
            detail=proc.stderr.decode("utf-8", "replace"),
        )
    return proc.stdout.decode("utf-8", "replace")


def ocr_pdf(data: bytes, *, read_page: PageReader | None = None, langs: str = OCR_LANGS) -> str:
    """Text of a scanned PDF. Nothing leaves this computer."""
    reader = read_page or _tesseract
    if read_page is None and not ocr_available():
        reader(b"", langs)  # raises the "Tesseract not found" error
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise UnparseableDocumentError(
            "This PDF could not be rendered for OCR. Paste the text of your CV instead.",
            detail=str(exc),
        ) from exc
    if len(pdf) > MAX_OCR_PAGES:
        raise UnparseableDocumentError(
            f"OCR reads up to {MAX_OCR_PAGES} pages, and this scan has {len(pdf)}."
        )
    pages: list[str] = []
    for index in range(len(pdf)):
        buffer = io.BytesIO()
        pdf[index].render(scale=PAGE_SCALE).to_pil().convert("L").save(buffer, "PNG")
        pages.append(reader(buffer.getvalue(), langs))
    return "\n\n".join(pages)
