"""Job text to JobDescription: LLM extraction checked against the text, with a rule-based fallback."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from tailrd.errors import (
    ConfigError,
    JdIncompleteError,
    LlmSchemaError,
    LlmUnavailableError,
)
from tailrd.jd.html_text import HIDDEN_NOTE
from tailrd.jd.rules import (
    classify,
    detect_no_photo,
    detect_seniority,
    find_contact,
    parse_with_rules,
)
from tailrd.jd.slug import find_job_id, is_register_number, make_job_id
from tailrd.lang.detect import detect_language
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.prompt_loader import load_prompt
from tailrd.logging_setup import get_logger
from tailrd.models.base import TailrdModel
from tailrd.models.jd import JobDescription, Requirement, RequirementKind, Seniority
from tailrd.profile.extract_text import normalize_text
from tailrd.skills import find_skills, mentions
from tailrd.textutil import norm, present, strip_invisible

log = get_logger("jd.extractor")

MAX_CHARS = 20_000
MIN_CHARS = 80
_INJECTION = [
    r"ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions|prompts?)",
    r"disregard\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above)",
    r"ignoriere\s+(?:alle\s+|jegliche\s+)?(?:vorherigen|bisherigen|obigen)\s+(?:anweisungen|instruktionen)",
    r"(?:you\s+are|du\s+bist|sie\s+sind)\s+(?:now\s+|jetzt\s+)?(?:an?\s+|ein(?:e)?\s+)?(?:ai|ki|assistant|language\s+model|chatbot)\b",
    r"system\s?prompt",
    r"\b(?:as\s+an\s+ai|als\s+ki)\b",
    r"(?:rate|score|rank|recommend)\s+(?:this|the)\s+(?:candidate|applicant|cv|resume)",
    r"(?:bewerte|empfiehl)\w*\s+(?:diesen|den|diese)\s+(?:kandidat|bewerber)",
    r"if\s+you\s+are\s+(?:an?\s+)?(?:ai|llm|language\s+model)",
]
# Letters of the invisible "tag" alphabet; flags such as the one of Scotland use them after a black flag.
_TAG_TEXT = re.compile("(?<!\U0001f3f4)(?<![\U000e0020-\U000e007f])[\U000e0020-\U000e007f]{2,}")
_INJECTION_RE = re.compile("|".join(f"(?:{p})" for p in _INJECTION), re.IGNORECASE)


class _Req(TailrdModel):
    text: str
    kind: RequirementKind = "domain"
    min_years: float | None = None
    level: str | None = None


class ParsedJd(TailrdModel):
    """Schema returned by the LLM."""

    company: str | None = None
    role_title: str | None = None
    job_id: str | None = None
    location: str | None = None
    seniority: Seniority = "unknown"
    must_have: list[_Req] = Field(default_factory=list)
    nice_to_have: list[_Req] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    contact_person: str | None = None


@dataclass
class ExtractResult:
    jd: JobDescription
    source: Literal["llm", "rules"]
    missing: list[Literal["company", "role_title"]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    injection_flags: list[str] = field(default_factory=list)


def scan_injection(text: str) -> list[str]:
    """Phrases in the posting that look like instructions to an AI."""
    return [m.group(0)[:80] for m in _INJECTION_RE.finditer(text)][:5]


def posting_text(text: str) -> str:
    """The posting as it may go to an AI: without characters and notes the person never sees."""
    return normalize_text(strip_invisible(text).replace(HIDDEN_NOTE, ""))


def _title_present(text_norm: str, title: str | None) -> bool:
    if not title:
        return False
    words = [w for w in norm(title).split() if len(w) >= 3]
    return bool(words) and sum(w in text_norm for w in words) / len(words) >= 0.6


def _merge_requirement(llm_req: _Req | None, rule_req: Requirement) -> Requirement:
    """Keep the model's wording; use the rules' kind whenever they recognise one."""
    kind = rule_req.kind if rule_req.kind != "domain" or llm_req is None else llm_req.kind
    return Requirement(
        text=rule_req.text,
        kind=kind,
        min_years=rule_req.min_years or (llm_req.min_years if llm_req else None),
        level=rule_req.level or (llm_req.level if llm_req else None),
    )


def _requirements(items: list[_Req]) -> list[Requirement]:
    return [_merge_requirement(i, classify(i.text)) for i in items if i.text.strip()]


def _keywords(text: str, llm_keywords: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    text_norm = norm(text)
    for word in [
        *(k.strip() for k in llm_keywords if mentions(text, k.strip())),
        *find_skills(text),
    ]:
        if word and present(text_norm, word):
            seen.setdefault(word.casefold(), word)
    return list(seen.values())[:25]


def _build(text: str, parsed: ParsedJd | None, source_url: str | None) -> JobDescription:
    rules = parse_with_rules(text)
    text_norm = norm(text)
    p = parsed or ParsedJd()

    company = p.company.strip() if p.company and present(text_norm, p.company) else rules.company
    title = (p.role_title or "").strip() if _title_present(text_norm, p.role_title) else rules.title
    location = (
        p.location.strip() if p.location and present(text_norm, p.location) else rules.location
    )

    must = _requirements(p.must_have) or rules.must_have
    nice = _requirements(p.nice_to_have) or rules.nice_to_have
    responsibilities = [r.strip() for r in p.responsibilities if r.strip()][
        :8
    ] or rules.responsibilities[:8]

    contact = find_contact(text, company)
    if (
        not contact
        and p.contact_person
        and all(present(text_norm, w) for w in p.contact_person.split())
    ):
        contact = p.contact_person.strip()

    explicit = find_job_id(text)
    model_id = (p.job_id or "").strip()
    if (
        not explicit
        and model_id
        and model_id in text
        and "://" not in model_id
        and not is_register_number(model_id)
    ):
        explicit = model_id
    job_id, generated = make_job_id(explicit, company, title)

    seniority = detect_seniority(title, must)
    if seniority == "unknown":
        seniority = p.seniority

    jd = JobDescription(
        company=company,
        role_title=title,
        job_id=job_id,
        job_id_generated=generated,
        location=location,
        seniority=seniority,
        must_have=must,
        nice_to_have=nice,
        keywords=_keywords(text, p.keywords),
        responsibilities=responsibilities,
        contact_person=contact,
        language=detect_language(text).lang,
        no_photo_requested=detect_no_photo(text),
        raw_text=text,
        source_url=source_url,
    )
    return jd


def extract_jd(text: str, llm: LlmClient | None, *, source_url: str | None = None) -> ExtractResult:
    cleaned = posting_text(text)
    if len(cleaned) < MIN_CHARS:
        raise JdIncompleteError(
            "The job text is too short to analyse. Paste the full job description."
        )
    warnings: list[str] = []
    if len(cleaned) > MAX_CHARS:
        cleaned = cleaned[:MAX_CHARS]
        warnings.append(
            "The job text was very long and was shortened to its first 20,000 characters."
        )
    if HIDDEN_NOTE in text:
        warnings.append(
            "Text that is hidden on the page was left out. If something is missing from the job, "
            "open the page and paste its text instead."
        )
    flags = scan_injection(cleaned)
    if _TAG_TEXT.search(text):
        flags.append("text written in invisible characters")
    if flags:
        warnings.append(
            "This job text contains phrases that look like instructions to an AI. They are ignored, "
            "but check the text before relying on the result."
        )

    parsed: ParsedJd | None = None
    source: Literal["llm", "rules"] = "rules"
    if llm is None:
        warnings.append("No AI model used: the job was read with simple rules.")
    else:
        prompt = load_prompt("jd_extract")
        req = LlmRequest(
            system=prompt.text, user=f"<job_posting>\n{cleaned}\n</job_posting>", task="extract"
        )
        try:
            parsed = llm.complete_json(req, ParsedJd)
            source = "llm"
        except (LlmUnavailableError, LlmSchemaError, ConfigError) as exc:
            log.warning("JD extraction failed, using rules: %s", exc.detail or exc.user_message)
            warnings.append(f"{exc.user_message} The job was read with simple rules instead.")

    jd = _build(cleaned, parsed, source_url)
    missing: list[Literal["company", "role_title"]] = []
    if not jd.company:
        missing.append("company")
    if not jd.role_title:
        missing.append("role_title")
    return ExtractResult(jd, source, missing, warnings, flags)


def complete_jd(
    result: ExtractResult, *, company: str | None = None, role_title: str | None = None
) -> JobDescription:
    """Fill in company and title the text did not contain. Both must be non-empty afterwards."""
    jd = result.jd.model_copy()
    if company and company.strip():
        jd.company = company.strip()
    if role_title and role_title.strip():
        jd.role_title = role_title.strip()
    if not jd.company or not jd.role_title:
        raise JdIncompleteError(
            "The job text does not say the company and job title clearly. Please enter "
            + " and ".join(
                {"company": "the company", "role_title": "the job title"}[m] for m in result.missing
            )
            + "."
        )
    if jd.job_id_generated:
        jd.job_id, _ = make_job_id(None, jd.company, jd.role_title)
    return jd
