"""One-off: build static Source Sans 3 instances from the OFL variable fonts.

Static instances embed more predictably in PDFs than variable fonts.
Usage: python scripts/build_fonts.py <dir with SourceSans3-VF.ttf and SourceSans3-Italic-VF.ttf>
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

OUT = Path(__file__).resolve().parents[1] / "src" / "assets" / "fonts"
WEIGHTS = {"Regular": 400, "SemiBold": 600, "Bold": 700}


def build(source: Path, style_suffix: str, weights: dict[str, int]) -> None:
    for name, wght in weights.items():
        font = TTFont(source)
        instanced = instantiateVariableFont(font, {"wght": wght}, inplace=False)
        label = (
            name
            if not style_suffix
            else (style_suffix if name == "Regular" else f"{name}{style_suffix}")
        )
        instanced.save(OUT / f"SourceSans3-{label}.ttf")


def main(src_dir: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    build(src_dir / "SourceSans3-VF.ttf", "", WEIGHTS)
    build(src_dir / "SourceSans3-Italic-VF.ttf", "Italic", {"Regular": 400})


if __name__ == "__main__":
    main(Path(sys.argv[1]))
