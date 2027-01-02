"""Second opinions from the review panel. Shown to the user, never part of a score."""

from __future__ import annotations

from typing import Literal

from tailrd.models.base import TailrdModel

Severity = Literal["low", "medium", "high"]


class ReviewNote(TailrdModel):
    critic: str
    where: str
    issue: str
    suggestion: str
    rewrite: str = ""  # proposed wording that passed the fact check
    withheld: str = ""  # why proposed wording was not shown (the verifier's reason)
    replaces: str = ""  # the passage `rewrite` can replace; empty when it cannot be applied
    applied: bool = False  # the user put the wording into the documents
    severity: Severity = "medium"
