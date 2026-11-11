"""Shared HTTP helpers for provider adapters."""

from __future__ import annotations

from typing import Any

import httpx

from tailrd.errors import LlmUnavailableError
from tailrd.llm.retry import TransientLlmError


def build_client(timeout: float, proxy: str = "") -> httpx.Client:
    """HTTP client for a remote provider; pass the corporate proxy explicitly if needed."""
    return httpx.Client(timeout=timeout, proxy=proxy or None)


def post_json(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any],
    provider: str,
) -> dict[str, Any]:
    try:
        resp = client.post(url, headers=headers, json=body)
    except httpx.ConnectError as exc:
        raise LlmUnavailableError(
            f"{provider} is not reachable. Check that the service is running or switch provider in Settings.",
            detail=str(exc),
        ) from exc
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TransientLlmError(f"{provider} network error: {type(exc).__name__}") from exc

    status = resp.status_code
    if status == 429 or status >= 500:
        retry_after: float | None = None
        header = resp.headers.get("retry-after")
        if header and header.replace(".", "", 1).isdigit():
            retry_after = float(header)
        raise TransientLlmError(f"{provider} returned HTTP {status}", retry_after)
    if status in (401, 403):
        raise LlmUnavailableError(
            f"{provider} rejected the API key. Check the key in your .env file.",
            detail=f"HTTP {status}",
        )
    if status >= 400:
        raise LlmUnavailableError(
            f"{provider} rejected the request (HTTP {status}). Check the model name in Settings.",
            detail=resp.text[:500],
        )
    try:
        data = resp.json()
    except ValueError as exc:
        raise TransientLlmError(f"{provider} returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise TransientLlmError(f"{provider} returned an unexpected reply")
    return data
