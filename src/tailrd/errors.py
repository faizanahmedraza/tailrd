"""Error taxonomy. Every error carries a plain-language message for the user."""

from __future__ import annotations

import traceback
from dataclasses import dataclass
from typing import Any


class TailrdError(Exception):
    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.detail = detail


class ConfigError(TailrdError):
    pass


class UnsupportedFileError(TailrdError):
    pass


class UnparseableDocumentError(TailrdError):
    pass


class ProfileValidationError(TailrdError):
    pass


class JdFetchError(TailrdError):
    pass


class BadLinkError(JdFetchError):
    """The link is malformed, its host does not exist, or it points at a local or private address."""


class PageStatusError(JdFetchError):
    """The page answered with an HTTP error status."""

    def __init__(self, user_message: str, status: int) -> None:
        super().__init__(user_message, detail=f"HTTP {status}")
        self.status = status


class JdIncompleteError(TailrdError):
    pass


class LlmUnavailableError(TailrdError):
    pass


class PlanLimitError(LlmUnavailableError):
    """The provider plan does not cover the request (no credits, billing off, feature not included)."""


class LlmSchemaError(TailrdError):
    pass


class PrivacyViolationError(TailrdError):
    pass


class VerificationError(TailrdError):
    pass


class LayoutFitError(TailrdError):
    pass


class RenderError(TailrdError):
    pass


class OutputPathError(TailrdError):
    pass


class MailError(TailrdError):
    """Reading Gmail failed: not set up, login refused, or the connection broke off."""


@dataclass(frozen=True)
class ErrorDetail:
    """Structured root-cause and traceback details for dev diagnostics."""

    error_type: str
    detail: str
    root_cause: str
    traceback: str


def _root_exception(exc: BaseException) -> BaseException:
    """Follow __cause__/__context__ links to the deepest underlying exception."""
    seen: set[int] = {id(exc)}
    cur = exc
    while True:
        nxt = cur.__cause__ or cur.__context__
        if nxt is None or id(nxt) in seen:
            return cur
        seen.add(id(nxt))
        cur = nxt


def extract_error_detail(exc: BaseException) -> ErrorDetail:
    """Build deep diagnostic details (type, detail, root cause, traceback) for an exception."""
    root = _root_exception(exc)
    root_cause = ""
    if root is not exc:
        root_msg = str(root).strip()
        root_cause = f"{type(root).__name__}: {root_msg}" if root_msg else type(root).__name__
    detail = exc.detail if isinstance(exc, TailrdError) else ""
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
    return ErrorDetail(
        error_type=type(exc).__name__,
        detail=detail,
        root_cause=root_cause,
        traceback=tb,
    )


def format_error_detail_terminal(exc: BaseException) -> str:
    """Format deep error diagnostics for terminal stderr output in dev mode."""
    info = extract_error_detail(exc)
    lines = ["--- Root Error Details (dev) ---", f"Type: {info.error_type}"]
    if info.detail:
        lines.append(f"Detail: {info.detail}")
    if info.root_cause:
        lines.append(f"Root cause: {info.root_cause}")
    if info.traceback:
        lines.append("Traceback:")
        lines.append(info.traceback)
    return "\n".join(lines)


GENERAL_HINT = (
    "Nothing was saved. Try again as it was, or go back and change something first. If it keeps "
    "happening, check the model settings or run tailrd doctor in a terminal."
)
LINK_HINT = (
    "Nothing was saved. Open the job in your browser, copy the job text (Ctrl+A, then Ctrl+C) "
    "and paste it into the job text box instead of the link."
)


def error_context(
    is_dev: bool,
    exc: BaseException,
    back: str,
    message: str | None = None,
) -> dict[str, Any]:
    """Build template context for error.html, including root error details only in dev."""
    msg = (
        message
        if message is not None
        else (exc.user_message if isinstance(exc, TailrdError) else str(exc) or "Unexpected error.")
    )
    # A job link that cannot be read has nothing to do with the AI model: say what works instead.
    link_problem = isinstance(exc, JdFetchError)
    return {
        "message": msg,
        "back": back,
        "hint": LINK_HINT if link_problem else GENERAL_HINT,
        "show_ai_settings": not link_problem,
        "error_detail": extract_error_detail(exc) if is_dev else None,
    }
