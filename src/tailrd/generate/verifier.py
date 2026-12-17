"""Fact check: every number, tool and name in generated text must come from the candidate's facts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from tailrd.llm.payload import Ledger
from tailrd.models.documents import CvContent, Lang
from tailrd.skills import find_skills, mentions
from tailrd.textutil import norm

IssueKind = Literal["number", "term", "name", "degree", "source"]

_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?![\w])")
_THOUSANDS = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?k\b", re.IGNORECASE)  # 50k, 1.5k
_GROUPED = re.compile(r"\d{1,3}(?:[.,]\d{3})+")  # 50,000 or 50.000
_CAMEL = re.compile(r"\b[A-Za-z]*[a-z][A-Z][A-Za-z]*\b")  # FastAPI, PostgreSQL, iPhone
_ALLCAPS = re.compile(r"\b[A-Z]{2,}[A-Z0-9]*\b")
_MIXED = re.compile(r"\b[A-Z]{2,}[a-z]+[A-Za-z0-9]*\b")  # MLflow, GPUs
_ALNUM_TOOL = re.compile(r"\b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{2,}\b")
_CAPITALISED = re.compile(r"\b[A-ZÄÖÜ][a-zäöüß]{2,}\b")
_DEGREES = (
    "bachelor",
    "master",
    "phd",
    "doktor",
    "mba",
    "diplom",
    "magister",
    "promotion",
    "habilitation",
)
_GENERIC_CAPS = {
    "CV", "PDF", "EU", "UK", "USA", "IT", "API", "APIS", "KPI", "KPIS", "GMBH", "AG", "SE", "KG", "UG",
    "CEO", "CTO", "QA", "DE", "EN", "OK", "FAQ", "SLA", "UI", "UX", "B2B", "B2C", "PM", "HR", "ERP", "CRM",
}  # fmt: skip
_EN_ALLOWED = {
    "english", "german", "french", "spanish", "italian", "january", "february", "march", "april", "may",
    "june", "july", "august", "september", "october", "november", "december", "monday", "tuesday",
    "wednesday", "thursday", "friday", "saturday", "sunday", "present", "european", "europe",
}  # fmt: skip


_EXONYMS = {
    "munich": "münchen", "cologne": "köln", "nuremberg": "nürnberg", "vienna": "wien",
    "zurich": "zürich", "germany": "deutschland", "austria": "österreich",
    "switzerland": "schweiz", "hanover": "hannover", "brunswick": "braunschweig",
}  # fmt: skip


def name_in(word: str, evidence_norm: str) -> bool:
    """True if the name, or its German form (Munich/München), appears in the normalised evidence."""
    german = _EXONYMS.get(word.lower())
    return norm(word) in evidence_norm or (german is not None and norm(german) in evidence_norm)


@dataclass(frozen=True)
class Issue:
    where: str  # for example "experience[exp-1] bullet 2"
    text: str
    kind: IssueKind
    detail: str

    def describe(self) -> str:
        return f"{self.where}: {self.detail} ({self.text!r})"


def _value(number: str) -> str:
    """One spelling per number: 50k, 50,000, 50.000 and 50000 are the same."""
    if number[-1] in "kK":
        return str(round(float(_value(number[:-1])) * 1000))
    if _GROUPED.fullmatch(number):
        return re.sub(r"[.,]", "", number)
    return number.replace(",", ".")


def _sentence_start_positions(text: str) -> set[int]:
    return {0, *(m.end() for m in re.finditer(r"[.!?:]\s+|\n+|^[-•]\s*|[—–]\s+", text))}


def check_text(text: str, evidence: str, lang: Lang, where: str) -> list[Issue]:
    """Issues for claims in text that the evidence does not support."""
    issues: list[Issue] = []
    ev_norm = norm(evidence)
    ev_numbers = {_value(n) for p in (_NUMBER, _THOUSANDS) for n in p.findall(evidence)}
    # A backed "50k" is settled here; the rest of the text is checked number by number.
    checked = _THOUSANDS.sub(lambda m: " " if _value(m[0]) in ev_numbers else m[0], text)

    for number in sorted({n for n in _NUMBER.findall(checked) if _value(n) not in ev_numbers}):
        issues.append(Issue(where, number, "number", f"the number {number} is not in your facts"))

    for skill in find_skills(text):
        if not mentions(evidence, skill):
            issues.append(Issue(where, skill, "term", f"{skill} is not in your facts"))

    seen: set[str] = {i.text.lower() for i in issues}
    for pattern in (_CAMEL, _ALLCAPS, _MIXED, _ALNUM_TOOL):
        for m in pattern.finditer(checked):
            token = m.group()
            if token.upper() in _GENERIC_CAPS or token.lower() in seen or norm(token) in ev_norm:
                continue
            if token.isdigit():
                continue
            seen.add(token.lower())
            issues.append(Issue(where, token, "term", f"'{token}' is not in your facts"))

    lowered = norm(text)
    for degree in _DEGREES:
        if re.search(rf"\b{degree}\b", lowered) and degree not in ev_norm:
            issues.append(Issue(where, degree, "degree", f"'{degree}' is not in your facts"))

    if lang == "en":  # German capitalises all nouns, so names cannot be told apart there
        starts = _sentence_start_positions(text)
        for m in _CAPITALISED.finditer(text):
            word = m.group()
            if m.start() in starts or word.lower() in _EN_ALLOWED or word.lower() in seen:
                continue
            if not name_in(word, ev_norm):
                seen.add(word.lower())
                issues.append(Issue(where, word, "name", f"'{word}' is not in your facts"))
    return issues


def _evidence_for(ledger: Ledger, source_ids: list[str]) -> str:
    by_id = {e.id: e.text for e in ledger.entries}
    wanted: list[str] = []
    for sid in source_ids:
        wanted.append(by_id.get(sid, ""))
        parent = sid.split(".")[0]
        if parent != sid:
            wanted.append(by_id.get(parent, ""))
    return "\n".join(w for w in wanted if w)


def verify_claim(
    text: str,
    source_ids: list[str],
    ledger: Ledger,
    lang: Lang,
    where: str,
    *,
    whole_ledger: bool = False,
    extra_evidence: str = "",
    name_evidence: str = "",
) -> list[Issue]:
    """Check one generated string against the facts it cites (plus facts about the job).

    name_evidence (the job text) only excuses capitalised names, never numbers or skills."""
    unknown = [s for s in source_ids if s not in ledger.ids()]
    if unknown:
        return [Issue(where, ", ".join(unknown), "source", "cites facts that do not exist")]
    if not source_ids and not whole_ledger:
        return [Issue(where, text[:60], "source", "does not say which fact it is based on")]
    evidence = (
        ledger.text() if whole_ledger or not source_ids else _evidence_for(ledger, source_ids)
    )
    issues = check_text(text, f"{evidence}\n{extra_evidence}", lang, where)
    if name_evidence:
        known = norm(name_evidence)
        issues = [i for i in issues if not (i.kind == "name" and name_in(i.text, known))]
    return issues


def verify_cv(cv: CvContent, ledger: Ledger) -> list[Issue]:
    """Check all generated text in an assembled CV. Structural fields come from the profile itself."""
    issues: list[Issue] = []
    if cv.summary:
        issues += verify_claim(
            cv.summary, cv.summary_sources, ledger, cv.language, "summary", whole_ledger=True
        )
    for section in cv.sections:
        for i, item in enumerate(section.items, start=1):
            for j, bullet in enumerate(item.bullets):
                sources = (
                    item.bullet_sources[j] if j < len(item.bullet_sources) else item.source_ids
                )
                where = f"{section.key} item {i} bullet {j + 1}"
                issues += verify_claim(bullet, sources, ledger, cv.language, where)
    return issues
