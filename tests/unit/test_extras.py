import pytest

from tailrd import extras
from tailrd.config import Settings
from tailrd.doctor import run_checks
from tailrd.errors import ConfigError


def test_known_extras() -> None:
    assert set(extras.EXTRAS) == {"mcp", "rag", "graph", "crew"}


def test_require_missing_extra_gives_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extras, "_importable", lambda _m: False)
    with pytest.raises(ConfigError) as exc:
        extras.require("rag")
    assert 'pip install -e ".[rag]"' in exc.value.user_message


def test_require_installed_extra_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extras, "_importable", lambda _m: True)
    extras.require("graph")


def test_require_unknown_extra() -> None:
    with pytest.raises(ValueError, match="unknown extra"):
        extras.require("nope")


def test_extra_needs_every_module(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extras, "_importable", lambda m: m == "langgraph")
    assert not extras.is_installed("graph")


def test_missing_parent_package_counts_as_not_installed() -> None:
    assert not extras._importable("tailrd_no_such_pkg.child")


def test_base_install_imports_no_extra() -> None:
    """Checked in a fresh interpreter: other tests in this process may have imported extras."""
    import subprocess
    import sys

    code = (
        "import sys, tailrd.cli, tailrd.api.main\n"
        "print(','.join(n for n in ('mcp', 'sqlite_vec', 'langgraph', 'crewai') if n in sys.modules))"
    )
    out = subprocess.run(  # noqa: S603 - fixed code, this interpreter
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == ""


def test_doctor_lists_extras_without_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extras, "_importable", lambda _m: False)
    monkeypatch.setattr("tailrd.doctor._check_chromium", lambda: None)
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake")  # type: ignore[call-arg]
    optional = [c for c in run_checks(settings) if c and c.name.startswith("Optional: ")]
    assert [c.name for c in optional] == [f"Optional: {n}" for n in extras.EXTRAS]
    assert all(c.ok for c in optional)
    assert 'pip install -e ".[mcp]"' in optional[0].message
