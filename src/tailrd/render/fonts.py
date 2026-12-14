"""Font registry: bundled files, licence check, German glyph coverage."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fontTools.ttLib import TTFont

from tailrd.paths import FONTS_DIR

REQUIRED_GLYPHS = "äöüÄÖÜß€"


@dataclass(frozen=True)
class FontFace:
    family: str
    weight: int
    style: str
    path: Path


DOC_FONT_CHOICES: list[tuple[str, str]] = [
    ("Source Sans 3", "Source Sans 3 (Standard — Clean Editorial Sans)"),
    ("Liberation Serif", "Liberation Serif (Classic Executive Serif — Times/Georgia style)"),
    ("DejaVu Serif", "DejaVu Serif (Traditional Academic & Book Serif)"),
    ("Liberation Sans", "Liberation Sans (Swiss Corporate Sans — Helvetica style)"),
    ("Ubuntu", "Ubuntu (Modern European Humanist Sans)"),
]

LINE_SPACING_CHOICES: list[tuple[float, str]] = [
    (1.15, "1.15 — Compact (fits more on 1 page)"),
    (1.25, "1.25 — Crisp business spacing"),
    (1.3, "1.30 — Standard (recommended default)"),
    (1.4, "1.40 — Comfortable (airy & easy to read)"),
    (1.5, "1.50 — Relaxed (generous executive spacing)"),
]

FONT_SIZE_CHOICES: list[tuple[float, str]] = [
    (0.0, "Layout default (recommended)"),
    (9.0, "9 pt — Small (fits the most)"),
    (9.5, "9.5 pt"),
    (10.0, "10 pt — Compact"),
    (10.5, "10.5 pt"),
    (11.0, "11 pt — Comfortable"),
    (11.5, "11.5 pt"),
    (12.0, "12 pt — Large (easy to read)"),
]

_DOC_FONTS: dict[str, list[tuple[int, str, str]]] = {
    "Source Sans 3": [
        (400, "normal", "SourceSans3-Regular.ttf"),
        (600, "normal", "SourceSans3-SemiBold.ttf"),
        (700, "normal", "SourceSans3-Bold.ttf"),
        (400, "italic", "SourceSans3-Italic.ttf"),
    ],
    "Liberation Serif": [
        (400, "normal", "LiberationSerif-Regular.ttf"),
        (600, "normal", "LiberationSerif-Bold.ttf"),
        (700, "normal", "LiberationSerif-Bold.ttf"),
        (400, "italic", "LiberationSerif-Italic.ttf"),
    ],
    "DejaVu Serif": [
        (400, "normal", "DejaVuSerif.ttf"),
        (600, "normal", "DejaVuSerif-Bold.ttf"),
        (700, "normal", "DejaVuSerif-Bold.ttf"),
        (400, "italic", "DejaVuSerif-Italic.ttf"),
    ],
    "Liberation Sans": [
        (400, "normal", "LiberationSans-Regular.ttf"),
        (600, "normal", "LiberationSans-Bold.ttf"),
        (700, "normal", "LiberationSans-Bold.ttf"),
        (400, "italic", "LiberationSans-Italic.ttf"),
    ],
    "Ubuntu": [
        (400, "normal", "Ubuntu-R.ttf"),
        (600, "normal", "Ubuntu-M.ttf"),
        (700, "normal", "Ubuntu-B.ttf"),
        (400, "italic", "Ubuntu-RI.ttf"),
    ],
}
_LICENCES = {
    "Source Sans 3": "OFL-SourceSans3.txt",
    "Barlow": "OFL-Barlow.txt",  # app UI only, served from fonts/ui
    "IBM Plex": "OFL-IBMPlex.txt",  # the same, for paths and code
    "Liberation Serif": "OFL-SourceSans3.txt",
    "DejaVu Serif": "OFL-SourceSans3.txt",
    "Liberation Sans": "OFL-SourceSans3.txt",
    "Ubuntu": "OFL-SourceSans3.txt",
}


def document_faces(family: str = "Source Sans 3", fonts_dir: Path = FONTS_DIR) -> list[FontFace]:
    if family not in _DOC_FONTS:
        raise KeyError(f"unknown document font: {family}")
    return [FontFace(family, w, s, fonts_dir / f) for w, s, f in _DOC_FONTS[family]]


def licence_present(family: str, fonts_dir: Path = FONTS_DIR) -> bool:
    return (fonts_dir / _LICENCES[family]).is_file()


def missing_glyphs(path: Path, required: str = REQUIRED_GLYPHS) -> str:
    cmap = TTFont(path)["cmap"].getBestCmap()
    return "".join(ch for ch in required if ord(ch) not in cmap)
