"""Rule-based helpers for job texts: requirement kinds, seniority, sections, simple fallback parse."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tailrd.models.jd import Requirement, RequirementKind, Seniority, names_company
from tailrd.skills import find_skills

_BULLET = re.compile(r"^\s*[-•*–·▪]\s+")
_LEGAL = r"(?:GmbH(?: & Co\. KG)?|AG|SE|KG|UG|Ltd\.?|Limited|Inc\.?|LLC|Corp\.?|plc|B\.V\.|S\.A\.)"
_COMPANY = re.compile(rf"([A-ZÄÖÜ][\w&.\-]*(?: [\w&.\-]+){{0,5}}? {_LEGAL})")
_LANG_WORDS = (
    r"(?:english|englisch|german|deutsch|french|französisch|spanish|spanisch|italian|italienisch)"
)
_CEFR = re.compile(r"\b([ABC][12])\b")
_YEARS = re.compile(
    r"(?:at least|mindestens|min\.?|über|more than|minimum of)?\s*(\d{1,2})\+?\s*(?:years?|jahre?n?)",
    re.I,
)
_NO_PHOTO = re.compile(
    r"ohne\s+(?:bewerbungs)?foto|kein(?:e)?\s+(?:bewerbungs)?(?:foto|bild)s?|no\s+photo|without\s+(?:a\s+)?photo|"
    r"do\s+not\s+(?:include|attach|send)\s+(?:a\s+)?photo|photo\s+not\s+required",
    re.I,
)
_CONTACT = re.compile(
    r"(?i:ansprechpartner(?:in)?(?:\s+ist)?|kontakt(?:person)?|contact(?:\s+person)?|"
    r"send\s+your\s+application\s+to|bewerbung\s+an|recruiter)\s*[:\s]\s*"
    # An avatar badge before the name ("JT Jonas Tillges" on JOIN) is not part of it.
    r"(?:(?P<initial>[A-ZÄÖÜ])[A-ZÄÖÜ]{1,2}\s+(?=(?P=initial)[a-zäöüß]))?"
    r"(?P<name>(?:(?:Herr|Frau|Mr\.?|Ms\.?|Mrs\.?|Dr\.?)\s+)?[A-ZÄÖÜ][\wäöüß-]+"
    # The name ends with its line and before a team label ("Hiring team") or job title ("CEO").
    r"(?:[^\S\n]+(?!(?:Hiring|Recruiting|Recruiter|Talent|HR|People|C[EFOPT]O|CHRO|VP|Head|Lead|"
    r"Founder|Co-?[Ff]ounder|Managing|Manager|Director|Gründer(?:in)?|Geschäftsführer(?:in)?)\b)"
    r"[A-ZÄÖÜ][\wäöüß-]+){1,2})"
)

HEAD_TASKS = ("what you will do", "what you'll do", "responsibilities", "your tasks", "your role",
              "deine aufgaben", "ihre aufgaben", "aufgaben", "dein job", "ihr job")  # fmt: skip
HEAD_MUST = ("must have", "must haves", "requirements", "what we are looking for", "your profile",
             "qualifications", "das bringst du mit", "das bringen sie mit", "dein profil", "ihr profil",
             "anforderungen", "voraussetzungen")  # fmt: skip
HEAD_NICE = ("nice to have", "nice to haves", "bonus", "preferred", "das wäre schön", "wünschenswert",
             "von vorteil", "wäre von vorteil", "idealerweise", "plus")  # fmt: skip


def detect_no_photo(text: str) -> bool:
    return bool(_NO_PHOTO.search(text))


def find_contact(text: str, company: str = "") -> str | None:
    """The first named person; "Kontakt: Acme GmbH" is a company and is skipped."""
    names = (m.group("name").strip() for m in _CONTACT.finditer(text))
    return next((n for n in names if not names_company(n, company)), None)


def detect_seniority(title: str, must_have: list[Requirement]) -> Seniority:
    t = title.lower()
    # "Internal" and "International" are not internships.
    if re.search(
        r"\b(intern(?:s|ships?)?\b|praktikum|praktikant|werkstudent|trainee|ausbildung)", t
    ):
        return "intern"
    if re.search(r"\b(lead|head of|leiter|leitung|principal|staff|director)\b", t):
        return "lead"
    if re.search(r"\b(senior|sr\.?)\b", t):
        return "senior"
    if re.search(r"\b(junior|jr\.?|berufseinsteiger|einsteiger|graduate|entry)\b", t):
        return "junior"
    years = [r.min_years for r in must_have if r.min_years]
    if years:
        top = max(years)
        return "senior" if top >= 5 else "mid" if top >= 2 else "junior"
    return "unknown"


def classify(text: str) -> Requirement:
    """Turn one requirement line into a typed Requirement using deterministic rules."""
    lowered = text.lower()
    kind: RequirementKind = "domain"
    level = None
    min_years = None
    if re.search(
        r"work permit|right to work|arbeitserlaubnis|arbeitsgenehmigung|visa|aufenthaltstitel|eu citizen",
        lowered,
    ):
        kind = "permit"
    elif re.search(_LANG_WORDS, lowered) and not find_skills(text):
        kind = "language"
        if m := _CEFR.search(text):
            level = m.group(1)
    elif re.search(r"certif|zertifi|lizenz|licen[cs]e", lowered):
        kind = "cert"
    elif m := _YEARS.search(text):
        kind = "years"
        min_years = float(m.group(1))
    elif find_skills(text):
        kind = "tool"
    elif re.search(r"communicat|kommunikation|team|selbst|eigenverantwort|teamf", lowered):
        kind = "soft"
    if min_years is None and (m := _YEARS.search(text)):
        min_years = float(m.group(1))
    return Requirement(text=text.strip(), kind=kind, min_years=min_years, level=level)


@dataclass
class RuleParse:
    title: str = ""
    company: str = ""
    location: str | None = None
    responsibilities: list[str] = field(default_factory=list)
    must_have: list[Requirement] = field(default_factory=list)
    nice_to_have: list[Requirement] = field(default_factory=list)


def _label(lines: list[str], *labels: str) -> str | None:
    for line in lines:
        m = re.match(rf"\s*(?:{'|'.join(labels)})\s*:\s*(.+)$", line, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return None


def parse_with_rules(text: str) -> RuleParse:
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    out = RuleParse()
    if lines:
        first = lines[0]
        out.title = re.sub(r"^(?:job|stelle|position|title)\s*:\s*", "", first, flags=re.I)
    out.company = _label(lines, "company", "unternehmen", "firma", "employer", "arbeitgeber") or ""
    out.location = _label(lines, "location", "standort", "ort", "arbeitsort")
    if not out.company:
        for ln in lines[:6]:
            if m := _COMPANY.search(ln):
                out.company = m.group(1).strip()
                rest = ln[m.end() :].strip(" ,|-")
                if rest and not out.location:
                    out.location = rest
                break
    mode: str | None = None
    for ln in lines[1:]:
        key = ln.rstrip(":").strip().casefold()
        if key in HEAD_TASKS:
            mode = "tasks"
        elif key in HEAD_NICE:
            mode = "nice"
        elif key in HEAD_MUST:
            mode = "must"
        elif _BULLET.match(ln):
            item = _BULLET.sub("", ln).strip()
            if mode == "tasks":
                out.responsibilities.append(item)
            elif mode == "must":
                out.must_have.append(classify(item))
            elif mode == "nice":
                out.nice_to_have.append(classify(item))
        elif len(ln) < 45 and not ln.endswith("."):
            mode = None
    return out
