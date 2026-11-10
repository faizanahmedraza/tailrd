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


_DOC_FONTS: dict[str, list[tuple[int, str, str]]] = {
    "Source Sans 3": [
        (400, "normal", "SourceSans3-Regular.ttf"),
        (600, "normal", "SourceSans3-SemiBold.ttf"),
        (700, "normal", "SourceSans3-Bold.ttf"),
        (400, "italic", "SourceSans3-Italic.ttf"),
    ],
}
_LICENCES = {"Source Sans 3": "OFL-SourceSans3.txt", "Inter": "OFL-Inter.txt"}


def document_faces(family: str = "Source Sans 3", fonts_dir: Path = FONTS_DIR) -> list[FontFace]:
    if family not in _DOC_FONTS:
        raise KeyError(f"unknown document font: {family}")
    return [FontFace(family, w, s, fonts_dir / f) for w, s, f in _DOC_FONTS[family]]


def licence_present(family: str, fonts_dir: Path = FONTS_DIR) -> bool:
    return (fonts_dir / _LICENCES[family]).is_file()


def missing_glyphs(path: Path, required: str = REQUIRED_GLYPHS) -> str:
    cmap = TTFont(path)["cmap"].getBestCmap()
    return "".join(ch for ch in required if ord(ch) not in cmap)
