"""Test tools that prove nothing leaves the machine (Phase 9, P9-02).

Every integration test for MCP, RAG, LangGraph and CrewAI uses these:
- `block_network` stops any connection or DNS lookup that is not loopback, so a framework that
  phones home (telemetry, its own model client) fails the test instead of sending data.
- `LeakRecorder` wraps an LLM client, records every request and runs the same privacy check as
  `GuardedLlmClient` on each one.
- `assert_no_personal_data` applies that check to any text, such as an MCP tool result.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any

import pytest

from tailrd.llm.base import LlmClient, LlmRequest, T
from tailrd.llm.payload import check_request
from tailrd.models.profile import Profile

_LOCAL_NAMES = frozenset({"localhost", "localhost.localdomain", ""})


class NetworkBlockedError(RuntimeError):
    """A test tried to reach a host that is not this machine."""


def _is_local_host(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    if not isinstance(host, str):
        return False
    if host.lower() in _LOCAL_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _is_local_address(sock: socket.socket, address: Any) -> bool:
    if getattr(socket, "AF_UNIX", None) is not None and sock.family == socket.AF_UNIX:
        return True
    host = address[0] if isinstance(address, tuple) and address else address
    return _is_local_host(host)


def block_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Allow only loopback and Unix sockets for the rest of the test.

    Returns the list of blocked attempts, so a test can also catch attempts that a library made
    in a background thread and swallowed."""
    attempts: list[str] = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if not _is_local_address(self, address):
            attempts.append(repr(address))
            raise NetworkBlockedError(f"network access blocked in tests: {address!r}")
        real_connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        if not _is_local_address(self, address):
            attempts.append(repr(address))
            raise NetworkBlockedError(f"network access blocked in tests: {address!r}")
        return real_connect_ex(self, address)

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None and not _is_local_host(host):
            attempts.append(repr(host))
            raise NetworkBlockedError(f"DNS lookup blocked in tests: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    return attempts


def assert_no_personal_data(text: str, profile: Profile) -> None:
    """Raise PrivacyViolationError if `text` carries anything that must stay local."""
    check_request(LlmRequest(system="", user=text), profile)


class LeakRecorder:
    """Wraps a client. Records every request and checks it, even if the caller skipped the guard."""

    def __init__(self, inner: LlmClient, profile: Profile) -> None:
        self._inner = inner
        self._profile = profile
        self.provider = inner.provider
        self.is_local = inner.is_local
        self.requests: list[LlmRequest] = []

    def _check(self, req: LlmRequest) -> None:
        self.requests.append(req)
        check_request(req, self._profile)

    def complete_text(self, req: LlmRequest) -> str:
        self._check(req)
        return self._inner.complete_text(req)

    def complete_json(self, req: LlmRequest, schema: type[T]) -> T:
        self._check(req)
        return self._inner.complete_json(req, schema)
