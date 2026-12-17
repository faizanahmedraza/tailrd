"""Reply numbers per job board and per CV version, and how often similar jobs led to an interview,
from the status history."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from tailrd.models.application import Application, StatusStep

NOT_RECORDED = "not recorded"


@dataclass
class ReplyRate:
    name: str
    sent: int = 0
    replies: int = 0  # any answer from the employer, a rejection included
    interviews: int = 0  # reached an interview or an offer

    @property
    def percent(self) -> int:
        return round(100 * self.replies / self.sent) if self.sent else 0


def _reached(steps: list[StatusStep]) -> set[str]:
    """The stages an application went through. Going back to "applied" or "draft" takes back the
    steps before it (a misread email), so they do not count as a reply."""
    stages: set[str] = set()
    for s in steps:
        if s.status in ("draft", "applied"):
            stages.clear()
        if s.status != "draft":
            stages.add(s.status)
    return stages


def _rates(
    apps: list[Application],
    histories: dict[int, list[StatusStep]],
    name_of: Callable[[Application], str],
) -> list[ReplyRate]:
    rates: dict[str, ReplyRate] = {}
    for app in apps:
        stages = _reached(histories.get(app.id or 0, []))
        if not stages - {"withdrawn"}:
            continue  # never sent
        name = name_of(app).strip() or NOT_RECORDED
        rate = rates.setdefault(name.casefold(), ReplyRate(name))
        rate.sent += 1
        rate.replies += bool(stages & {"interview", "offer", "rejected"})
        rate.interviews += bool(stages & {"interview", "offer"})
    return sorted(rates.values(), key=lambda r: (r.name == NOT_RECORDED, -r.sent, r.name))


def by_source(apps: list[Application], histories: dict[int, list[StatusStep]]) -> list[ReplyRate]:
    return _rates(apps, histories, lambda a: a.source)


def by_cv_version(
    apps: list[Application], histories: dict[int, list[StatusStep]]
) -> list[ReplyRate]:
    return _rates(apps, histories, lambda a: a.cv_version)


SETTLED_DAYS = 30  # sent longer ago without an answer: counted as no interview
MIN_SIMILAR = 50  # fewer finished similar jobs say too little, so all jobs are used
# Words that say nothing about the field of a job.
_GENERIC = frozenset(
    {
        "senior", "junior", "lead", "principal", "staff", "mid", "level", "intern", "trainee",
        "werkstudent", "working", "student", "engineer", "engineering", "developer", "software",
        "entwickler", "entwicklerin", "ingenieur", "ingenieurin", "softwareentwickler",
        "softwareentwicklerin", "specialist", "expert", "manager", "remote", "hybrid", "and",
        "und", "for", "für", "the", "of", "in", "im", "with", "mit", "all", "genders",
    }
)  # fmt: skip


@dataclass(frozen=True)
class PastResults:
    """Finished applications and how many of them led to an interview."""

    sent: int = 0
    interviews: int = 0
    similar: bool = False  # only jobs with a similar title were counted


def _role_words(role: str) -> set[str]:
    text = re.sub(r"\([^)]*\)", " ", role.casefold())
    text = re.sub(r"\b(full|back|front)[\s-]+(stack|end)\b", r"\1\2", text)
    return {w for w in re.findall(r"[^\W\d_]{2,}", text) if w not in _GENERIC}


def past_results(
    apps: list[Application], histories: dict[int, list[StatusStep]], role: str, today: date
) -> PastResults:
    """Results for jobs with a title like `role`, or for all jobs when there are too few. Jobs
    sent recently without an answer are left out: they can still go either way."""
    wanted = _role_words(role)
    everything: list[bool] = []
    similar: list[bool] = []
    for app in apps:
        stages = _reached(histories.get(app.id or 0, []))
        interview = bool(stages & {"interview", "offer"})
        sent = app.applied_moment
        waiting = sent is not None and (today - sent.date()).days <= SETTLED_DAYS
        unanswered = "applied" in stages and "withdrawn" not in stages and not waiting
        if not (interview or "rejected" in stages or unanswered):
            continue
        everything.append(interview)
        words = _role_words(app.role)
        # shortcut: compares title words only, use the RAG index if titles turn out too coarse
        if words and wanted and len(words & wanted) / min(len(words), len(wanted)) > 0.5:
            similar.append(interview)
    chosen = similar if len(similar) >= MIN_SIMILAR else everything
    return PastResults(len(chosen), sum(chosen), chosen is similar)
