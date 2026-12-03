"""What is indexed: profile facts, answered gap questions and earlier applications."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from tailrd.llm.payload import Ledger, build_ledger
from tailrd.models.application import Application
from tailrd.models.profile import AnswerRecord, Profile

Kind = Literal["fact", "answer", "job"]
JOB_TEXT_CHARS = 3000


@dataclass(frozen=True)
class Doc:
    id: str  # "<kind>:<key>"
    kind: Kind
    text: str  # what is searched
    label: str = ""  # what is shown (an answer, or "Role at Company (status)")
    extra: str = ""  # an answer's question text, or a job's role title


def fact_docs(ledger: Ledger) -> list[Doc]:
    return [Doc(f"fact:{e.id}", "fact", e.text) for e in ledger.entries]


def answer_docs(records: list[AnswerRecord]) -> list[Doc]:
    latest: dict[str, AnswerRecord] = {}
    for r in records:
        if r.status == "answered" and (r.answer or "").strip():
            latest[r.question_key] = r
    return [
        Doc(f"answer:{k}", "answer", r.question, label=(r.answer or "").strip(), extra=r.question)
        for k, r in sorted(latest.items())
    ]


def _job_text(app: Application) -> str:
    if not app.run_dir:
        return ""
    path = Path(app.run_dir) / "jd.txt"
    try:
        return path.read_text(encoding="utf-8")[:JOB_TEXT_CHARS] if path.is_file() else ""
    except OSError:
        return ""


def job_docs(apps: list[Application]) -> list[Doc]:
    return [
        Doc(
            f"job:{a.id}",
            "job",
            f"{a.role} at {a.company}. {_job_text(a)}".strip(),
            label=f"{a.role} at {a.company} ({a.status})",
            extra=a.role,
        )
        for a in apps
        if a.id is not None
    ]


def build_corpus(
    profile: Profile, records: list[AnswerRecord], apps: list[Application]
) -> list[Doc]:
    return [*fact_docs(build_ledger(profile)), *answer_docs(records), *job_docs(apps)]
