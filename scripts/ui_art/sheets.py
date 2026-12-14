"""Export large pictures of the app's own layouts (made-up data) for the Home picture.

Usage: python scripts/ui_art/sheets.py <out dir>, then render them with `hero.py` in Blender.
"""

import shutil
import sys
import tempfile
from pathlib import Path

from tailrd.render import preview
from tailrd.render.engine import TemplateRegistry

LETTER = "modern_letter"
CVS = ("modern_two_column", "dark_sidebar", "executive_banner")
# The sample CV is short; these made-up lines fill the page, so it looks like a finished document.
MORE_EXPERIENCE = """
- Wrote the data dictionary that 5 teams use to agree on sales and margin figures.
- Trained 20 colleagues to answer their own questions in Power BI.
"""
MORE_JOBS = """
- Found the 3 routes behind most late deliveries and tracked them until they ran on time.

Working Student Reporting, Harbour Foods, Leeds
Oct 2018 - Aug 2020
- Kept the weekly stock report for 8 warehouses correct and on time.
- Moved 40 spreadsheets into one SQL database.
"""
MORE_PROJECTS = """
Store opening hours map (SQL, Python): public tool that shows which shops near you are open now.
Train delay diary (pandas): two years of commuter train delays, collected and charted every day.
"""


def fuller_sample(folder: Path) -> None:
    """Copy the preview sample and add the lines above to the English CV and letter."""
    shutil.copytree(preview.PREVIEW_DIR, folder, dirs_exist_ok=True)
    cv = folder / "cv_en.txt"
    text = cv.read_text(encoding="utf-8")
    text = text.replace("one reporting model.\n", "one reporting model." + MORE_EXPERIENCE)
    text = text.replace("for the forecasting team.\n", "for the forecasting team." + MORE_JOBS)
    cv.write_text(text.rstrip() + MORE_PROJECTS, encoding="utf-8")


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    preview.PAGE_SCALE = 3.4  # about 2000 x 2860 px, so the text stays readable in the render
    registry = TemplateRegistry()
    with tempfile.TemporaryDirectory() as folder:
        fuller_sample(Path(folder))
        preview.PREVIEW_DIR = Path(folder)
        for name in CVS:
            (out / f"{name}.png").write_bytes(preview._render_cv(registry.get("cv", name), "en"))
        (out / f"{LETTER}.png").write_bytes(
            preview._render_letter(registry.get("letter", LETTER), "en")
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
