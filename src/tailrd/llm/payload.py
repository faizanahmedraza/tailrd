"""The privacy boundary: what may be sent to an LLM when writing documents.

Only the fact ledger (work history, education, skills, ...) and the job text go out. Name, contact
details, birth data, nationality, marital status, photo and signature never do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from tailrd.errors import PrivacyViolationError
from tailrd.llm.base import LlmClient, LlmRequest, T
from tailrd.models.profile import Profile

_DIGITS = re.compile(r"\D")


@dataclass(frozen=True)
class LedgerEntry:
    id: str
    text: str


@dataclass
class Ledger:
    """Numbered facts the writer may use. Also the evidence the verifier checks against."""

    entries: list[LedgerEntry] = field(default_factory=list)

    def add(self, entry_id: str, text: str) -> None:
        if text.strip():
            self.entries.append(LedgerEntry(entry_id, text.strip()))

    def ids(self) -> set[str]:
        return {e.id for e in self.entries}

    def text(self) -> str:
        return "\n".join(e.text for e in self.entries)

    def render(self) -> str:
        return "\n".join(f"[{e.id}] {e.text}" for e in self.entries)


def _span(start: str, end: str | None) -> str:
    return f"{start} to {end or 'present'}"


def _ym(d: object) -> str:
    year = getattr(d, "year", None)
    month = getattr(d, "month", None)
    return f"{year}-{month:02d}" if month else str(year)


def build_ledger(profile: Profile, answers: list[tuple[str, str]] | None = None) -> Ledger:
    """Allow-list of profile content. Anything not added here is never sent."""
    led = Ledger()
    led.add("summary", profile.summary or "")
    for e in profile.experience:
        where = f", {e.location}" if e.location else ""
        tag = (
            " [optional: include only if relevant to this job]"
            if e.include == "if_relevant"
            else ""
        )
        led.add(
            e.id,
            f"{e.title} at {e.company}{where} ({_span(_ym(e.start), _ym(e.end) if e.end else None)}){tag}",
        )
        for i, b in enumerate(e.bullets, start=1):
            led.add(f"{e.id}.b{i}", b.full_text)
        if e.technologies:
            led.add(f"{e.id}.tech", "Technologies: " + ", ".join(e.technologies))
    for d in profile.education:
        parts = [d.degree, d.field or "", f"at {d.institution}"]
        period = (
            _span(_ym(d.start), _ym(d.end)) if d.start and d.end else (_ym(d.end) if d.end else "")
        )
        grade = f"grade {d.grade}" if d.grade else ""
        led.add(d.id, ", ".join(p for p in (" ".join(x for x in parts if x), period, grade) if p))
        for i, n in enumerate(d.notes, start=1):
            led.add(f"{d.id}.n{i}", n)
    for p in profile.projects:
        tech = f" ({', '.join(p.technologies)})" if p.technologies else ""
        led.add(p.id, f"{p.name}{tech}: {p.description}".strip(": "))
        for i, b in enumerate(p.bullets, start=1):
            led.add(f"{p.id}.b{i}", b.full_text)
    for i, s in enumerate(profile.skills, start=1):
        extra = ", ".join(
            x for x in (s.category, s.level, f"{s.years:g} years" if s.years else None) if x
        )
        led.add(f"skill-{i}", f"{s.name}" + (f" ({extra})" if extra else ""))
    for c in profile.certifications:
        when = f", {_ym(c.date)}" if c.date else ""
        led.add(c.id, f"{c.name}{' by ' + c.issuer if c.issuer else ''}{when}")
    for i, lang in enumerate(profile.languages, start=1):
        led.add(f"lang-{i}", f"{lang.language}: {lang.level}")
    for i, text in enumerate(profile.interests, start=1):
        led.add(f"int-{i}", text)
    x = profile.extras  # salary, permit expiry, sponsorship and consent choices stay local
    led.add(
        "extra.work_authorization", f"Work authorization: {x.work_authorization or ''}".strip(": ")
    )
    led.add("extra.location", f"Location: {x.location or ''}".strip(": "))
    led.add("extra.eu_work_permit", f"EU work permit: {x.eu_work_permit or ''}".strip(": "))
    led.add("extra.relocation", f"Relocation: {x.relocation or ''}".strip(": "))
    if x.work_mode:
        led.add("extra.work_mode", f"Work mode / onsite preference: {x.work_mode}")
    led.add("extra.notice_period", f"Notice period: {x.notice_period or ''}".strip(": "))
    for i, (question, answer) in enumerate(answers or [], start=1):
        led.add(f"ans-{i}", f"Confirmed by the candidate. Question: {question} Answer: {answer}")
    return led


def forbidden_values(profile: Profile) -> list[str]:
    """Exact strings that must never appear in a request."""
    c, p = profile.contact, profile.personal
    values = [
        c.full_name,
        c.email or "",
        c.address.street or "",
        p.photo_file or "",
        p.signature_file or "",
    ]
    for ref in profile.references:
        values += [ref.name, ref.email or ""]
    if p.birth_date:
        d: date = p.birth_date
        values += [
            d.isoformat(),
            f"{d.day:02d}.{d.month:02d}.{d.year}",
            f"{d.day}.{d.month}.{d.year}",
        ]
    return [v for v in (s.strip() for s in values) if len(v) >= 4]


def _phone_digits_list(profile: Profile) -> list[str]:
    raw_phones = [profile.contact.phone or "", *(r.phone or "" for r in profile.references)]
    return [digits for raw in raw_phones if len(digits := _DIGITS.sub("", raw)) >= 7]


def redact_personal(text: str, profile: Profile, replacement: str = "[kept private]") -> str:
    """Replace any personal values from `profile` in `text` before exposing it to an agent."""
    raw_phones = [profile.contact.phone or "", *(r.phone or "" for r in profile.references)]
    values = [*forbidden_values(profile), *(p.strip() for p in raw_phones)]
    for value in sorted({v for v in values if len(v) >= 4}, key=len, reverse=True):
        text = re.sub(re.escape(value), replacement, text, flags=re.IGNORECASE)
    return text


def check_request(req: LlmRequest, profile: Profile) -> None:
    """Raise if the request carries something that must stay local."""
    haystack = f"{req.system}\n{req.user}"
    lowered = haystack.lower()
    for value in forbidden_values(profile):
        if value.lower() in lowered:
            raise PrivacyViolationError(
                "A request was stopped because it contained personal data that must stay on this computer.",
                detail="forbidden value found in LLM request",
            )
    haystack_digits = _DIGITS.sub("", haystack)
    for phone in _phone_digits_list(profile):
        if phone in haystack_digits:
            raise PrivacyViolationError(
                "A request was stopped because it contained a phone number.",
                detail="phone number in request",
            )


class GuardedLlmClient:
    """Wraps a client and refuses to send requests that contain personal data."""

    def __init__(self, inner: LlmClient, profile: Profile) -> None:
        self._inner = inner
        self._profile = profile
        self.provider = inner.provider
        self.is_local = inner.is_local

    def complete_text(self, req: LlmRequest) -> str:
        check_request(req, self._profile)
        return self._inner.complete_text(req)

    def complete_json(self, req: LlmRequest, schema: type[T]) -> T:
        check_request(req, self._profile)
        return self._inner.complete_json(req, schema)


def preview(requests: list[LlmRequest]) -> str:
    """Exactly what will be sent, for the 'what is sent' screen."""
    blocks = []
    for i, r in enumerate(requests, start=1):
        blocks.append(f"--- Request {i} ({r.task}) ---\nSYSTEM:\n{r.system}\n\nUSER:\n{r.user}")
    return "\n\n".join(blocks)
