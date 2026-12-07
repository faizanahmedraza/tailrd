"""Tests for TAILRD_ENV (dev/prod) and detailed root error output in CLI and UI."""

from __future__ import annotations

from pathlib import Path

import pytest
import typer
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tailrd.api.main import create_app
from tailrd.cli_common import handle_errors
from tailrd.config import Settings, get_settings
from tailrd.errors import (
    ConfigError,
    JdFetchError,
    TailrdError,
    error_context,
    format_error_detail_terminal,
)


def test_app_env_defaults_and_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TAILRD_ENV", raising=False)
    s_default = Settings(_env_file=None)
    assert s_default.app_env == "prod"
    assert s_default.is_prod is True
    assert s_default.is_dev is False

    for raw, expected in [
        ("dev", "dev"),
        ("DEV", "dev"),
        ("development", "dev"),
        ("prod", "prod"),
        ("Production", "prod"),
    ]:
        monkeypatch.setenv("TAILRD_ENV", raw)
        s = Settings(_env_file=None)
        assert s.app_env == expected
        assert s.is_dev is (expected == "dev")

    monkeypatch.setenv("TAILRD_ENV", "staging")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_format_error_detail_terminal_walks_root_cause() -> None:
    try:
        try:
            raise ValueError("bad token")
        except ValueError as root:
            raise ConfigError("Key is invalid.", detail="HTTP 401 from provider") from root
    except ConfigError as exc:
        out = format_error_detail_terminal(exc)

    assert "--- Root Error Details (dev) ---" in out
    assert "Type: ConfigError" in out
    assert "Detail: HTTP 401 from provider" in out
    assert "Root cause: ValueError: bad token" in out
    assert "Traceback:" in out
    assert "ValueError: bad token" in out


def test_error_context_respects_is_dev() -> None:
    exc = ConfigError("Missing key.", detail="GEMINI_API_KEY empty")
    prod_ctx = error_context(False, exc, "/settings")
    assert prod_ctx["message"] == "Missing key."
    assert prod_ctx["back"] == "/settings"
    assert prod_ctx["error_detail"] is None

    dev_ctx = error_context(True, exc, "/settings")
    assert dev_ctx["error_detail"] is not None
    assert dev_ctx["error_detail"].error_type == "ConfigError"
    assert dev_ctx["error_detail"].detail == "GEMINI_API_KEY empty"


def test_a_job_link_problem_advises_pasting_the_text_not_the_model_settings() -> None:
    link = error_context(False, JdFetchError("The website did not answer in time."), "/jobs/new")
    assert "paste it into the job text box" in link["hint"] and not link["show_ai_settings"]
    other = error_context(False, ConfigError("Missing key."), "/settings")
    assert "model settings" in other["hint"] and other["show_ai_settings"]


def test_cli_handle_errors_dev_vs_prod(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    @handle_errors
    def boom() -> None:
        try:
            raise RuntimeError("socket timeout")
        except RuntimeError as root:
            raise TailrdError("Request failed.", detail="upstream 504") from root

    get_settings.cache_clear()
    try:
        monkeypatch.setenv("TAILRD_ENV", "prod")
        get_settings.cache_clear()
        with pytest.raises(typer.Exit):
            boom()
        prod_err = capsys.readouterr().err
        assert "Request failed." in prod_err
        assert "Root Error Details" not in prod_err

        monkeypatch.setenv("TAILRD_ENV", "dev")
        get_settings.cache_clear()
        with pytest.raises(typer.Exit):
            boom()
        dev_err = capsys.readouterr().err
        assert "Request failed." in dev_err
        assert "Root Error Details (dev)" in dev_err
        assert "Detail: upstream 504" in dev_err
        assert "Root cause: RuntimeError: socket timeout" in dev_err
    finally:
        get_settings.cache_clear()


def _make_client(tmp_path: Path, app_env: str) -> TestClient:
    settings = Settings(_env_file=None, app_env=app_env, data_dir=tmp_path / "data")
    app = create_app(settings=settings)

    @app.get("/_test/tailrd-error")
    async def _tailrd_err() -> None:
        try:
            raise KeyError("missing_field")
        except KeyError as root:
            raise ConfigError("Bad config.", detail="field X missing") from root

    @app.get("/_test/unexpected-error")
    async def _unexpected_err() -> None:
        raise ZeroDivisionError("boom")

    return TestClient(app, raise_server_exceptions=False)


def test_ui_tailrd_error_json_dev_vs_prod(tmp_path: Path) -> None:
    prod_client = _make_client(tmp_path / "prod", "prod")
    r_prod = prod_client.get("/_test/tailrd-error")
    assert r_prod.status_code == 400
    assert r_prod.json() == {"error": "Bad config."}

    dev_client = _make_client(tmp_path / "dev", "dev")
    r_dev = dev_client.get("/_test/tailrd-error")
    assert r_dev.status_code == 400
    body = r_dev.json()
    assert body["error"] == "Bad config."
    assert body["error_type"] == "ConfigError"
    assert body["detail"] == "field X missing"
    assert body["root_cause"] == "KeyError: 'missing_field'"
    assert "ZeroDivisionError" not in body["traceback"]
    assert "ConfigError" in body["traceback"]


def test_ui_unexpected_error_html_dev_vs_prod(tmp_path: Path) -> None:
    prod_client = _make_client(tmp_path / "prod", "prod")
    r_prod = prod_client.get("/_test/unexpected-error", headers={"accept": "text/html"})
    assert r_prod.status_code == 500
    assert "An unexpected internal error occurred." in r_prod.text
    assert "Root Error Details (dev)" not in r_prod.text
    assert "ZeroDivisionError" not in r_prod.text

    dev_client = _make_client(tmp_path / "dev", "dev")
    r_dev = dev_client.get("/_test/unexpected-error", headers={"accept": "text/html"})
    assert r_dev.status_code == 500
    assert "Root Error Details (dev)" in r_dev.text
    assert "ZeroDivisionError" in r_dev.text
