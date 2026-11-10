"""Retry with exponential backoff and jitter for transient LLM failures."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

from tailrd.errors import LlmUnavailableError
from tailrd.logging_setup import get_logger

T = TypeVar("T")
log = get_logger("llm.retry")


class TransientLlmError(Exception):
    """429, 5xx, or timeout. Safe to retry."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def call_with_retry(
    fn: Callable[[], T],
    *,
    max_attempts: int = 4,
    base_delay: float = 1.0,
    max_delay: float = 20.0,
    sleep: Callable[[float], None] | None = None,
) -> T:
    do_sleep = sleep or time.sleep
    last: TransientLlmError | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except TransientLlmError as exc:
            last = exc
            if attempt == max_attempts:
                break
            backoff = min(max_delay, base_delay * 2 ** (attempt - 1))
            delay = exc.retry_after if exc.retry_after is not None else backoff
            delay = min(max_delay, delay) + random.uniform(0, 0.25 * backoff)  # noqa: S311
            log.warning("LLM call failed (%s), retry %d/%d", exc, attempt, max_attempts - 1)
            do_sleep(delay)
    raise LlmUnavailableError(
        "The AI provider is not responding or is rate limiting you. "
        "Wait a moment and retry, or switch provider in Settings.",
        detail=str(last),
    )
