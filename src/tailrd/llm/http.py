"""Shared HTTP helpers for provider adapters."""

from __future__ import annotations

from typing import Any

import httpx

from tailrd.errors import LlmUnavailableError, PlanLimitError
from tailrd.llm.retry import TransientLlmError


def build_client(timeout: float, proxy: str = "") -> httpx.Client:
    """HTTP client for a remote provider; pass the corporate proxy explicitly if needed."""
    return httpx.Client(timeout=timeout, proxy=proxy or None)


# Phrases providers use when the account has no credits or billing is off.
_BILLING_HINTS = (
    "insufficient_quota",
    "credit balance",
    "billing",
    "payment required",
    "purchase credits",
    "upgrade your plan",
)
# On HTTP 429 only these mean "no money left"; Gemini's ordinary per-minute limit also says
# "check your plan and billing details" and must stay a retryable rate limit.
_BILLING_HINTS_429 = ("insufficient_quota", "credit balance")
# Phrases used when a feature (such as web search) is not part of the plan or model.
_FEATURE_HINTS = (
    "not supported",
    "not enabled",
    "not available",
    "unsupported",
    "not allowed",
    "permission",
    "grounding",
    "web_search",
    "google_search",
)
_FEATURE_HINTS_429 = ("grounding", "search")


def plan_limit_error(
    provider: str, status: int, body: str, feature: str = ""
) -> PlanLimitError | None:
    """A PlanLimitError when the reply says the plan does not cover the request, else None."""
    text = body.casefold()
    billing = _BILLING_HINTS_429 if status == 429 else _BILLING_HINTS
    if status == 402 or (status < 500 and any(h in text for h in billing)):
        what = feature or "this request"
        return PlanLimitError(
            f"Your {provider} plan does not cover {what}: it asks for credits or pay-per-use "
            f"billing. Tailrd stopped here and did not run it. Add credits or turn on billing in "
            f"your {provider} account, or switch provider in Settings.",
            detail=f"HTTP {status}: {body[:500]}",
        )
    hints = _FEATURE_HINTS_429 if status == 429 else _FEATURE_HINTS
    if feature and status in (400, 403, 404, 429) and any(h in text for h in hints):
        limit = " or its free limit for today is used up" if status == 429 else ""
        return PlanLimitError(
            f"Your {provider} plan or model does not include {feature}{limit}. Tailrd stopped "
            f"here and did not ask for more. Check your {provider} plan (some need billing turned "
            "on for this), choose another model or provider in Settings, or try again later.",
            detail=f"HTTP {status}: {body[:500]}",
        )
    return None


def post_json(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any],
    provider: str,
    feature: str = "",
) -> dict[str, Any]:
    """POST and return the JSON reply. `feature` names an optional paid tool, for clearer errors."""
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
    if status >= 400 and (limit := plan_limit_error(provider, status, resp.text, feature)):
        raise limit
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
