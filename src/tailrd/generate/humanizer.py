"""Humanizer: flag AI-sounding and cliched writing, fix what code can fix, rewrite the rest by sentence."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from functools import lru_cache

import yaml
from pydantic import Field

from tailrd.errors import ConfigError, LlmSchemaError, LlmUnavailableError
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.payload import Ledger
from tailrd.models.base import TailrdModel
from tailrd.models.documents import Lang
from tailrd.paths import HUMANIZER_DIR

MIN_WORDS = 250
MAX_WORDS = 350
MAX_DASHES = 2
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_BULLET_LINE = re.compile(r"^\s*(?:[-•*–▪·]|\d+[.)])\s+", re.MULTILINE)
_EM_DASH = re.compile(r"\s*—\s*|\s+–\s+")


@dataclass(frozen=True)
class Flag:
    rule: str  # phrase | bullets | dashes | length | rhythm | starts
    text: str
    reason: str
    paragraph: int = -1  # index of the paragraph, -1 if it concerns the whole text

    def describe(self) -> str:
        return f"{self.reason}: {self.text!r}" if self.text else self.reason


@lru_cache
def _rules(lang: Lang) -> list[tuple[re.Pattern[str], str]]:
    path = HUMANIZER_DIR / f"banned_{lang}.yaml"
    try:
        items = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(
            f"The writing-style list {path.name} could not be read.", detail=str(exc)
        ) from exc
    return [(re.compile(i["pattern"], re.IGNORECASE), i["reason"]) for i in items]


def words(paragraphs: list[str]) -> int:
    return sum(len(p.split()) for p in paragraphs)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text.strip()) if s.strip()]


def fix_dashes(paragraphs: list[str]) -> list[str]:
    """Keep at most two long dashes in the whole text; turn the rest into commas."""
    left = MAX_DASHES
    out = []
    for p in paragraphs:

        def repl(m: re.Match[str]) -> str:
            nonlocal left
            if left > 0:
                left -= 1
                return m.group(0)
            upper_next = m.string[m.end() : m.end() + 1].isupper()
            return ". " if upper_next else ", "

        out.append(_EM_DASH.sub(repl, p))
    return out


def scan_phrases(paragraphs: list[str], lang: Lang) -> list[Flag]:
    flags = []
    for i, p in enumerate(paragraphs):
        for pattern, reason in _rules(lang):
            for m in pattern.finditer(p):
                flags.append(Flag("phrase", m.group(0), reason, i))
    return flags


def scan_structure(paragraphs: list[str], lang: Lang) -> list[Flag]:
    flags: list[Flag] = []
    joined = "\n".join(paragraphs)
    if _BULLET_LINE.search(joined):
        flags.append(Flag("bullets", "", "the letter must be prose, not a list"))
    count = words(paragraphs)
    if count < MIN_WORDS:
        flags.append(
            Flag("length", f"{count} words", f"too short, write {MIN_WORDS} to {MAX_WORDS} words")
        )
    elif count > MAX_WORDS:
        flags.append(
            Flag("length", f"{count} words", f"too long, write {MIN_WORDS} to {MAX_WORDS} words")
        )
    if len(_EM_DASH.findall(joined)) > MAX_DASHES:
        flags.append(Flag("dashes", "", f"use at most {MAX_DASHES} long dashes"))
    sents = [s for p in paragraphs for s in sentences(p)]
    lengths = [len(s.split()) for s in sents]
    spread = statistics.pstdev(lengths) / statistics.mean(lengths) if len(lengths) >= 6 else 1.0
    if spread < 0.3:
        flags.append(
            Flag("rhythm", "", "all sentences have a similar length; mix short and long ones")
        )
    starts = [" ".join(s.split()[:2]).lower() for s in sents if len(s.split()) > 2]
    for start in {s for s in starts if starts.count(s) > 2}:
        flags.append(Flag("starts", start, "too many sentences begin the same way"))
    return flags


def scan(paragraphs: list[str], lang: Lang) -> list[Flag]:
    return [*scan_phrases(paragraphs, lang), *scan_structure(paragraphs, lang)]


class _Rewrite(TailrdModel):
    index: int
    text: str


class _Rewrites(TailrdModel):
    items: list[_Rewrite] = Field(default_factory=list)


@dataclass
class HumanizeResult:
    paragraphs: list[str]
    changes: list[tuple[str, str]]  # (before, after)


def rewrite_flagged_sentences(
    paragraphs: list[str], lang: Lang, llm: LlmClient | None, ledger: Ledger
) -> HumanizeResult:
    """Send only sentences with banned phrases for a rewrite; keep the rest untouched."""
    flags = [f for f in scan_phrases(paragraphs, lang) if f.rule == "phrase"]
    if not flags or llm is None:
        return HumanizeResult(paragraphs, [])
    targets: list[tuple[int, int, str]] = []  # paragraph, sentence index, text
    for pi, p in enumerate(paragraphs):
        for si, s in enumerate(sentences(p)):
            if any(f.paragraph == pi and f.text.lower() in s.lower() for f in flags):
                targets.append((pi, si, s))
    if not targets:
        return HumanizeResult(paragraphs, [])
    language = "German" if lang == "de" else "English"
    listing = "\n".join(f"{n}: {s}" for n, (_, _, s) in enumerate(targets))
    reasons = "; ".join(sorted({f.reason for f in flags}))
    req = LlmRequest(
        system=(
            f"You rewrite single sentences of a cover letter in {language} so they sound like a real person. "
            "Keep the meaning and every fact exactly. Do not add facts, numbers, tools, or names. "
            "Remove stock phrases and buzzwords; use plain, direct wording. One sentence in, one sentence out."
        ),
        user=f"Problems to fix: {reasons}.\nCandidate facts (for reference only):\n{ledger.render()}\n\n"
        f"Sentences:\n{listing}",
        task="write",
        temperature=0.4,
    )
    try:
        rewrites = llm.complete_json(req, _Rewrites)
    except (LlmUnavailableError, LlmSchemaError, ConfigError):
        return HumanizeResult(paragraphs, [])
    changes: list[tuple[str, str]] = []
    new = list(paragraphs)
    by_par: dict[int, list[str]] = {pi: sentences(p) for pi, p in enumerate(paragraphs)}
    for r in rewrites.items:
        if 0 <= r.index < len(targets) and r.text.strip():
            pi, si, old = targets[r.index]
            by_par[pi][si] = r.text.strip()
            changes.append((old, r.text.strip()))
    for pi, sents in by_par.items():
        new[pi] = " ".join(sents)
    return HumanizeResult(new, changes)
