import io
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from helpers import make_pdf
from tailrd.errors import UnparseableDocumentError
from tailrd.profile import ocr
from tailrd.profile.extract_text import extract_text

CV = (
    "Alex Morgan\nData Analyst\nalex@example.com\n\nExperience\nData Analyst, BrightMart Ltd, London\n"
    "03/2022 - present\n- Built weekly dashboards\n\nSkills\nPython, SQL"
)


def scan_pdf(pages: int = 1) -> bytes:
    """A PDF that only holds a picture, like a scanner makes."""
    images = [Image.new("RGB", (600, 800), "white") for _ in range(pages)]
    buffer = io.BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:])
    return buffer.getvalue()


def test_scan_without_opt_in_explains_ocr_and_never_runs_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_a: object, **_k: object) -> str:
        raise AssertionError("OCR must not run without opt-in")

    monkeypatch.setattr("tailrd.profile.extract_text.ocr_pdf", boom)
    with pytest.raises(UnparseableDocumentError) as err:
        extract_text(scan_pdf(), "scan.pdf", max_bytes=10**7)
    assert (
        "turn on OCR" in err.value.user_message
        and "runs on this computer" in err.value.user_message
    )


def test_opt_in_reads_every_page_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def fake_read(png: bytes, langs: str) -> str:
        seen.append(langs)
        assert png.startswith(b"\x89PNG")
        return CV if len(seen) == 1 else "Page two"

    monkeypatch.setattr(
        "tailrd.profile.extract_text.ocr_pdf",
        lambda data: ocr.ocr_pdf(data, read_page=fake_read),
    )
    text = extract_text(scan_pdf(2), "scan.pdf", max_bytes=10**7, ocr=True)
    assert text.startswith("Alex Morgan") and text.endswith("Page two")
    assert seen == ["deu+eng", "deu+eng"]


def test_text_pdfs_skip_ocr_even_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tailrd.profile.extract_text.ocr_pdf", lambda _d: pytest.fail("not needed"))
    assert "Alex Morgan" in extract_text(
        make_pdf(CV.splitlines()), "cv.pdf", max_bytes=10**7, ocr=True
    )


def test_missing_tesseract_is_explained(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ocr.shutil, "which", lambda _name: None)
    monkeypatch.setattr(ocr, "WINDOWS_EXE", tmp_path / "tesseract.exe")
    assert not ocr.ocr_available()
    with pytest.raises(UnparseableDocumentError) as err:
        extract_text(scan_pdf(), "scan.pdf", max_bytes=10**7, ocr=True)
    assert "Tesseract" in err.value.user_message and "paste" in err.value.user_message
    (tmp_path / "tesseract.exe").touch()  # installed on Windows, but not on PATH
    assert ocr.ocr_available()


def test_too_many_pages_are_refused() -> None:
    with pytest.raises(UnparseableDocumentError, match="up to 6 pages"):
        ocr.ocr_pdf(scan_pdf(7), read_page=lambda _p, _l: "x")


def test_tesseract_is_called_with_fixed_local_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(cmd)
        assert kw["timeout"] == 120 and "shell" not in kw
        return subprocess.CompletedProcess(cmd, 0, "Grüße".encode(), b"")

    monkeypatch.setattr(ocr.shutil, "which", lambda _name: "C:/tess/tesseract.exe")
    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    assert ocr._tesseract(b"png", "deu+eng") == "Grüße"
    assert calls[0][0] == "C:/tess/tesseract.exe" and calls[0][2:] == ["stdout", "-l", "deu+eng"]


def test_tesseract_failure_is_reported_in_plain_words(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr.shutil, "which", lambda _name: "tesseract")
    monkeypatch.setattr(
        ocr.subprocess,
        "run",
        lambda cmd, **_k: subprocess.CompletedProcess(cmd, 1, b"", b"no deu.traineddata"),
    )
    with pytest.raises(UnparseableDocumentError, match="language data"):
        ocr._tesseract(b"png", "deu+eng")


@pytest.mark.skipif(not ocr.ocr_available(), reason="Tesseract is not installed")
def test_real_tesseract_reads_a_rendered_page() -> None:
    from PIL import ImageDraw, ImageFont

    img = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(img).text(
        (40, 100), "Experience Python Analyst", fill="black", font=ImageFont.load_default(size=48)
    )
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    assert "Python" in ocr._tesseract(buffer.getvalue(), "eng")
