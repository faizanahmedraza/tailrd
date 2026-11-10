"""WCAG contrast of every text and control token pair, light and dark."""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parent.parent.parent / "src" / "web" / "static" / "app.css").read_text(
    encoding="utf-8"
)
TEXT_PAIRS = [
    ("text", "bg"), ("text", "surface"), ("text", "surface-2"),
    ("text-muted", "bg"), ("text-muted", "surface"), ("text-muted", "surface-2"),
    ("primary", "bg"), ("primary", "surface"), ("primary", "surface-2"),
    ("on-primary", "primary"),
    ("success", "surface"), ("warning", "surface"), ("danger", "surface"),
    ("success", "bg"), ("warning", "bg"), ("danger", "bg"),
]  # fmt: skip
UI_PAIRS = [
    ("border-strong", "bg"),
    ("border-strong", "surface"),
    ("focus", "bg"),
    ("focus", "surface"),
]


def _tokens(block: str) -> dict[str, str]:
    return dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9A-Fa-f]{6})", block))


def _blocks() -> dict[str, dict[str, str]]:
    light = re.search(r"^:root \{(.*?)\}", CSS, re.S | re.M)
    dark = re.search(r':root:not\(\[data-theme="light"\]\) \{(.*?)\}', CSS, re.S)
    forced = re.search(r':root\[data-theme="dark"\] \{(.*?)\}', CSS, re.S)
    assert light and dark and forced
    return {
        "light": _tokens(light.group(1)),
        "dark": _tokens(dark.group(1)),
        "forced": _tokens(forced.group(1)),
    }


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_forced_dark_matches_system_dark() -> None:
    blocks = _blocks()
    assert blocks["dark"] == blocks["forced"]


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_text_pairs_reach_aa(theme: str) -> None:
    tokens = _blocks()[theme]
    low = {
        f"{fg}/{bg}": round(contrast(tokens[fg], tokens[bg]), 2)
        for fg, bg in TEXT_PAIRS
        if contrast(tokens[fg], tokens[bg]) < 4.5
    }
    assert not low, f"{theme}: below 4.5:1 -> {low}"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_control_borders_and_focus_reach_3_to_1(theme: str) -> None:
    tokens = _blocks()[theme]
    low = {
        f"{fg}/{bg}": round(contrast(tokens[fg], tokens[bg]), 2)
        for fg, bg in UI_PAIRS
        if contrast(tokens[fg], tokens[bg]) < 3.0
    }
    assert not low, f"{theme}: below 3:1 -> {low}"
