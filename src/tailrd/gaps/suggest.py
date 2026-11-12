"""Optional AI suggestions for gap questions. Only answers backed by the profile survive."""

from __future__ import annotations

import re

from pydantic import Field

from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.payload import GuardedLlmClient, Ledger, build_ledger
from tailrd.llm.prompt_loader import load_prompt
from tailrd.models.base import TailrdModel
from tailrd.models.gaps import Gap
from tailrd.models.profile import Profile

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
MAX_ANSWER_CHARS = 300
MAX_OPTIONS = 3


class Option(TailrdModel):
    answer: str = ""
    source_ids: list[str] = Field(default_factory=list)


class Suggestion(TailrdModel):
    key: str
    options: list[Option] = Field(default_factory=list)


class SuggestionBatch(TailrdModel):
    suggestions: list[Suggestion] = Field(default_factory=list)


def _backed(o: Option, ledger: Ledger, kind: str) -> bool:
    answer = o.answer.strip()
    if not answer or len(answer) > MAX_ANSWER_CHARS or not o.source_ids:
        return False
    by_id = {e.id: e.text for e in ledger.entries}
    if any(i not in by_id for i in o.source_ids):
        return False
    if kind == "number" and not _NUMBER.fullmatch(answer):
        return False
    evidence = " ".join(by_id[i] for i in o.source_ids)
    return all(n in evidence for n in _NUMBER.findall(answer))


def suggest_answers(profile: Profile, gaps: list[Gap], llm: LlmClient) -> dict[str, list[str]]:
    """Question key to up to three answers the profile supports. Questions without any are left out."""
    if not gaps:
        return {}
    ledger = build_ledger(profile)
    questions = "\n".join(
        f'- key "{g.question.key}" ({g.question.kind}): {g.question.text}' for g in gaps
    )
    request = LlmRequest(
        system=load_prompt("answer_suggest").text,
        user=f"Candidate facts:\n{ledger.render()}\n\nQuestions:\n{questions}",
        task="write",
        temperature=0.1,
    )
    batch = GuardedLlmClient(llm, profile).complete_json(request, SuggestionBatch)
    kinds = {g.question.key: g.question.kind for g in gaps}
    result: dict[str, list[str]] = {}
    for s in batch.suggestions:
        if s.key not in kinds:
            continue
        good = [o.answer.strip() for o in s.options if _backed(o, ledger, kinds[s.key])]
        unique = list(dict.fromkeys(good))[:MAX_OPTIONS]
        if unique:
            result[s.key] = unique
    return result
