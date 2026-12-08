"""Phase 9 groundwork: network blocking, leak recorder and banned-API lint actually catch leaks."""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from privacy_guard import LeakRecorder, NetworkBlockedError, assert_no_personal_data
from tailrd.errors import PrivacyViolationError
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.profile import Profile
from tailrd.profile.rules import parse_with_rules

ROOT = Path(__file__).resolve().parents[2]
CV = (ROOT / "tests" / "fixtures" / "cv_de.txt").read_text(encoding="utf-8")


def profile() -> Profile:
    return parse_with_rules(CV)


@pytest.mark.usefixtures("no_network")
def test_external_connection_is_blocked() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s, pytest.raises(NetworkBlockedError):
        s.connect(("203.0.113.1", 80))  # TEST-NET-3, never routed


@pytest.mark.usefixtures("no_network")
def test_dns_lookup_is_blocked() -> None:
    with pytest.raises(NetworkBlockedError):
        socket.getaddrinfo("example.com", 443)


@pytest.mark.usefixtures("no_network")
def test_http_client_cannot_reach_the_internet() -> None:
    with pytest.raises((NetworkBlockedError, httpx.HTTPError)):
        httpx.get("https://example.com", timeout=2)


@pytest.mark.usefixtures("no_network")
def test_loopback_still_works() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=2):
            pass


def test_recorder_stops_a_leaking_request() -> None:
    p = profile()
    rec = LeakRecorder(FakeLlmClient(), p)
    with pytest.raises(PrivacyViolationError):
        rec.complete_text(LlmRequest(system="", user=f"Write about {p.contact.full_name}"))
    assert len(rec.requests) == 1  # recorded even though it was refused


def test_recorder_passes_a_clean_request() -> None:
    rec = LeakRecorder(FakeLlmClient(lambda _r: "ok"), profile())
    assert rec.complete_text(LlmRequest(system="", user="Python, SQL, REST")) == "ok"
    assert [r.user for r in rec.requests] == ["Python, SQL, REST"]


def test_text_check_catches_contact_data() -> None:
    p = profile()
    assert p.contact.email
    with pytest.raises(PrivacyViolationError):
        assert_no_personal_data(f"Reach me at {p.contact.email}", p)
    assert_no_personal_data("Softwareentwicklerin, Python, REST", p)


BANNED_IMPORTS = [
    "import litellm",
    "from langchain_openai import ChatOpenAI",
    "from langchain_core.language_models import BaseChatModel",
    "import openai",
    "from crewai import LLM",
]


def test_banned_model_clients_fail_lint(tmp_path: Path) -> None:
    for i, line in enumerate(BANNED_IMPORTS):
        (tmp_path / f"leak{i}.py").write_text(f'"""Probe."""\n\n{line}\n', encoding="utf-8")
    result = subprocess.run(  # noqa: S603 - fixed arguments, our own interpreter
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--config", str(ROOT / "pyproject.toml"),
         "--select", "TID251", str(tmp_path)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode != 0
    for i in range(len(BANNED_IMPORTS)):
        assert f"leak{i}.py" in result.stdout, BANNED_IMPORTS[i]
