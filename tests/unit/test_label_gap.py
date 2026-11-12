from datetime import date
from pathlib import Path

import pdfplumber
import pytest

from tailrd.models.documents import ApplicationOptions, CvContent, CvItem, CvSection
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context
from tailrd.render.engine import TemplateRegistry, render_html

ROOT = Path(__file__).parent.parent.parent
PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
REGISTRY = TemplateRegistry()
LABEL = "Agentic AI & LLM Systems"


@pytest.fixture(scope="module")
def renderer():  # type: ignore[no-untyped-def]
    with ChromiumRenderer() as r:
        yield r


MM = 25.4 / 72


def _render(renderer, layout: str, label: str):  # type: ignore[no-untyped-def]
    import io

    cv = CvContent(
        language="de",
        sections=[
            CvSection(key="skills", items=[CvItem(title=label, text="LangGraph, LangChain")])
        ],
    )
    options = ApplicationOptions(
        language="de", layout=layout, include_photo=False, include_signature=False,
        place="München", date=date(2026, 11, 7),
    )  # fmt: skip
    lay = REGISTRY.get("cv", layout)
    pdf = renderer.render(render_html(lay, cv_context(lay, cv, PROFILE, options, Assets())))
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return doc.pages[0].extract_words()


def test_the_german_label_column_keeps_its_padding(renderer) -> None:  # type: ignore[no-untyped-def]
    # A word longer than the column breaks inside it and never runs into the gap before the text.
    words = _render(renderer, "lebenslauf_de", "Programmiersprachenverzeichnisse")
    heading = next(w for w in words if w["text"] == "Kenntnisse")
    label = [w for w in words if w["top"] > heading["top"] and w["x0"] * MM < 22]
    assert label and max(w["x1"] for w in label) * MM <= 20 + 34 + 0.8


@pytest.mark.parametrize("layout", ["ats_safe", "minimal_centered"])
def test_a_long_label_gets_its_own_line_in_flowing_layouts(renderer, layout: str) -> None:  # type: ignore[no-untyped-def]
    words = _render(renderer, layout, LABEL)
    last = next(w for w in words if w["text"] == "Systems:")
    text = next(w for w in words if w["text"] == "LangGraph,")
    assert text["top"] - last["top"] > 5  # below the label, not squeezed beside the colon
    short = _render(renderer, layout, "Tools")  # a short label stays on the line with its text
    assert (
        abs(
            next(w for w in short if w["text"] == "LangGraph,")["top"]
            - next(w for w in short if w["text"] == "Tools:")["top"]
        )
        < 2
    )
