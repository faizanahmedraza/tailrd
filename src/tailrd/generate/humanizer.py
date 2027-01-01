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
from tailrd.models.documents import CvContent, Lang
from tailrd.models.jd import JobDescription
from tailrd.paths import HUMANIZER_DIR
from tailrd.textutil import sentences

MIN_WORDS = 250
MAX_WORDS = 350
MAX_DASHES = 2
COPIED_WORDS = 5  # this many words in a row from the posting read as pasted back
_BULLET_LINE = re.compile(r"^\s*(?:[-•*–▪·]|\d+[.)])\s+", re.MULTILINE)
_EM_DASH = re.compile(r"\s*—\s*|\s+–\s+")


@dataclass(frozen=True)
class Flag:
    rule: str  # phrase | bullets | dashes | length | rhythm | starts
    text: str
    reason: str
    paragraph: int = -1  # index of the paragraph, -1 if it concerns the whole text
    where: str = ""  # CV only: the job or project the line belongs to, or "summary"
    line: str = ""  # the whole sentence or CV line the phrase is in

    def describe(self) -> str:
        """For the model: what to fix, with the line when the model has to find it again."""
        found = f"{self.reason}: {self.text!r}" if self.text else self.reason
        if self.where:
            return (
                f'{self.where}: "{self.line}": {found}' if self.line else f"{self.where}: {found}"
            )
        return found

    def message(self, doc: str) -> str:
        """For the person: which document, where in it, the sentence, and what to change."""
        place = self.where or (f"paragraph {self.paragraph + 1}" if self.paragraph >= 0 else "")
        head = f"{doc}, {place}" if place else doc
        if self.rule == "phrase" and self.text:
            said = f' "{self.line}"' if self.line else ""
            return f'{head}:{said} Replace "{self.text}" ({self.reason}).'
        return f"{head}: {self.describe()}."


@lru_cache
def _rules(lang: Lang, cv: bool = False) -> list[tuple[re.Pattern[str], str]]:
    path = HUMANIZER_DIR / f"banned_{lang}.yaml"
    try:
        items = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(
            f"The writing-style list {path.name} could not be read.", detail=str(exc)
        ) from exc
    return [
        (re.compile(i["pattern"], re.IGNORECASE), i["reason"])
        for i in items
        if not cv or i.get("cv", True)
    ]


def words(paragraphs: list[str]) -> int:
    return sum(len(p.split()) for p in paragraphs)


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


_WORD = re.compile(r"\w+(?:['’]\w+)*")


def _runs(tokens: list[str]) -> list[tuple[str, ...]]:
    return [tuple(tokens[i : i + COPIED_WORDS]) for i in range(len(tokens) - COPIED_WORDS + 1)]


def _tokens(text: str) -> list[str]:
    return [m.group(0).casefold().replace("’", "'") for m in _WORD.finditer(text)]


@dataclass(frozen=True)
class PostingPhrases:
    """Word runs of a posting that the candidate should not hand back as their own words."""

    runs: frozenset[tuple[str, ...]] = frozenset()
    names: frozenset[str] = frozenset()  # company, job title and skills: meant to be repeated


NO_POSTING = PostingPhrases()


def posting_phrases(jd: JobDescription, own_facts: str) -> PostingPhrases:
    """Left out: what the candidate's own facts say too, and runs of mostly small words ("work
    closely with the team"), which are nobody's wording."""
    named = [jd.company, jd.role_title, jd.location or "", jd.contact_person or "", *jd.keywords]
    names = frozenset(_tokens(" ".join(named)))

    def runs_of(text: str) -> set[tuple[str, ...]]:
        return set(_runs([t for t in _tokens(text) if t not in names]))

    runs = {r for r in runs_of(jd.raw_text) if sum(len(w) >= 5 for w in r) >= 3}
    return PostingPhrases(frozenset(runs - runs_of(own_facts)), names)


def scan_copied(paragraphs: list[str], posting: PostingPhrases) -> list[Flag]:
    """Passages taken word for word from the posting, each as one flag."""
    flags = []
    for i, p in enumerate(paragraphs):
        for line in sentences(p):
            words_at = [
                m for m in _WORD.finditer(line) if _tokens(m.group(0))[0] not in posting.names
            ]
            spans: list[tuple[int, int]] = []
            for n, run in enumerate(_runs([_tokens(m.group(0))[0] for m in words_at])):
                if run not in posting.runs:
                    continue
                start, end = words_at[n].start(), words_at[n + COPIED_WORDS - 1].end()
                if spans and start <= spans[-1][1]:
                    start = spans.pop()[0]
                spans.append((start, end))
            flags += [
                Flag(
                    "phrase",
                    line[a:b],
                    "copied from the posting; say it in your own words",
                    i,
                    line=line,
                )
                for a, b in spans
            ]
    return flags


def scan_phrases(
    paragraphs: list[str], lang: Lang, *, cv: bool = False, posting: PostingPhrases = NO_POSTING
) -> list[Flag]:
    """Stock phrases, and passages copied from the posting, per paragraph. `cv` leaves out words
    with a plain technical meaning."""
    flags = scan_copied(paragraphs, posting)
    for i, p in enumerate(paragraphs):
        sents = sentences(p)
        for pattern, reason in _rules(lang, cv):
            for m in pattern.finditer(p):
                found = m.group(0)
                line = next((x for x in sents if found.lower() in x.lower()), "")
                flags.append(Flag("phrase", found, reason, i, line=line))
    return flags


def scan_cv(cv: CvContent, lang: Lang, posting: PostingPhrases = NO_POSTING) -> list[Flag]:
    """Stock and copied phrases in what the model writes: summary, job and project bullets."""
    lines: list[tuple[str, str]] = []
    if cv.summary:
        lines.append(("summary", cv.summary))
    for section in cv.sections:
        if section.key not in ("experience", "projects"):
            continue
        for item in section.items:
            label = " at ".join(p for p in (item.title, item.subtitle) if p) or section.key
            lines += [(label, b) for b in item.bullets]
    return [
        Flag(f.rule, f.text, f.reason, where=label, line=line)
        for label, line in lines
        for f in scan_phrases([line], lang, cv=True, posting=posting)
    ]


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


def scan(paragraphs: list[str], lang: Lang, posting: PostingPhrases = NO_POSTING) -> list[Flag]:
    return [*scan_phrases(paragraphs, lang, posting=posting), *scan_structure(paragraphs, lang)]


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
    paragraphs: list[str],
    lang: Lang,
    llm: LlmClient | None,
    ledger: Ledger,
    posting: PostingPhrases = NO_POSTING,
) -> HumanizeResult:
    """Send only sentences with banned or copied phrases for a rewrite; keep the rest untouched."""
    flags = scan_phrases(paragraphs, lang, posting=posting)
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
    reasons = "; ".join(sorted({f.describe() for f in flags}))
    req = LlmRequest(
        system=(
            f"You rewrite single sentences of a cover letter in {language} so they sound like a real person "
            "wrote them, not a template or an AI. Keep the meaning and every fact exactly: every number, "
            "tool, employer, company and role name stays as it is. Do not add facts, numbers, tools, or names. "
            "Remove the flagged stock phrase or buzzword and say the same thing in plain, direct words, "
            "the way the candidate would say it to a colleague. Prefer a concrete verb over an adjective. "
            "Do not swap one cliché for another, and do not use 'not only ... but also', 'Moreover', "
            "'Furthermore', long dashes, or a trailing '..., ensuring ...' clause, and avoid the other "
            "signs of AI writing: puffed-up significance, promotional words, 'rather than' contrasts, "
            "vague attributions, recaps, semicolons, and Markdown. Keep each sentence about "
            "as long as the original. "
            + ("Keep the formal 'Sie'. " if lang == "de" else "")
            + "One sentence in, one sentence out."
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
