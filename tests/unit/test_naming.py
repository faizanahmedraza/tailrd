from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tailrd.errors import OutputPathError
from tailrd.fsutil import ensure_inside
from tailrd.output.naming import sanitize_component


def test_basic_sanitising() -> None:
    assert sanitize_component("Müller & Söhne GmbH") == "Müller-Söhne-GmbH"
    assert sanitize_component("Straße") == "Straße"
    assert sanitize_component("a/b\\c:d*e?") == "a-b-c-d-e"
    assert sanitize_component("   ") == "unnamed"
    assert sanitize_component("CON") == "CON_"
    assert sanitize_component("x" * 200) == "x" * 60


@given(st.text())
def test_never_escapes_or_breaks_windows_rules(raw: str) -> None:
    name = sanitize_component(raw)
    assert name and len(name) <= 61
    assert not set(name) & set('<>:"/\\|?*\x00.')
    assert name.casefold() not in {"con", "nul", "aux", "prn"}
    assert not name.endswith((" ", "."))


def test_ensure_inside(tmp_path: Path) -> None:
    assert ensure_inside(tmp_path, tmp_path / "a" / "b.pdf")
    with pytest.raises(OutputPathError):
        ensure_inside(tmp_path, tmp_path / ".." / "evil")
