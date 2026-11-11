"""Rule-based CV parser. Used for contact details (always) and as a fallback without an LLM."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tailrd.models.profile import (
    Address,
    Bullet,
    Certification,
    Contact,
    Education,
    Experience,
    LanguageSkill,
    Link,
    PartialDate,
    Profile,
    Project,
    Skill,
)
from tailrd.profile.dateparse import find_last_date, find_range

HEADINGS: dict[str, str] = {
    **dict.fromkeys(["summary", "profile", "about me", "profil", "kurzprofil", "über mich"], "summary"),
    **dict.fromkeys(
        ["experience", "work experience", "professional experience", "employment",
         "berufserfahrung", "arbeitserfahrung", "beruflicher werdegang"],
        "experience",
    ),
    **dict.fromkeys(["education", "ausbildung", "studium", "bildung", "akademischer werdegang"], "education"),
    **dict.fromkeys(
        ["skills", "technical skills", "kenntnisse", "fähigkeiten", "kompetenzen", "it-kenntnisse"],
        "skills",
    ),
    **dict.fromkeys(["languages", "sprachen", "sprachkenntnisse"], "languages"),
    **dict.fromkeys(
        ["certifications", "certificates", "zertifikate", "zertifizierungen", "weiterbildung"],
        "certifications",
    ),
    **dict.fromkeys(["projects", "projekte"], "projects"),
    **dict.fromkeys(["interests", "hobbies", "interessen"], "interests"),
}  # fmt: skip

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?<![\w/])\+?\d[\d\s()/.-]{7,}\d(?!\w)")
URL_RE = re.compile(
    r"(?<![@\w])(?:https?://|www\.)?(?:[\w-]+\.)+(?:com|de|io|dev|net|org|me|xyz)(?:/[^\s,;|]*)?",
    re.IGNORECASE,
)
DE_ADDRESS_RE = re.compile(
    r"(?P<street>[^,|]*?\d+\s?[a-zA-Z]?)\s*,\s*(?P<zip>\d{5})\s+(?P<city>[^,|]+)"
)
BULLET_RE = re.compile(r"^\s*[-•*–·▪]\s+")
DEGREE_RE = re.compile(
    r"^(?P<degree>(?:B\.?\s?Sc\.?|M\.?\s?Sc\.?|B\.?\s?A\.?|M\.?\s?A\.?|B\.?\s?Eng\.?|M\.?\s?Eng\.?|"
    r"MBA|PhD|Bachelor|Master|Diplom|Abitur|Ausbildung)(?=\s|$))\s*(?P<field>.*)$",
    re.IGNORECASE,
)
GRADE_RE = re.compile(
    r"(?:grade|note|gpa|abschlussnote)\s*:?\s*(\d(?:[.,:]\d{1,2})?)", re.IGNORECASE
)
NATIVE_WORDS = {"native", "muttersprache", "mother tongue", "muttersprachler", "muttersprachlich"}


def split_sections(text: str) -> tuple[list[str], dict[str, list[str]]]:
    header: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw in text.split("\n"):
        line = raw.strip()
        key = HEADINGS.get(line.rstrip(":").strip().casefold()) if len(line) < 40 else None
        if key:
            current = key
            sections.setdefault(key, [])
        elif line:
            (header if current is None else sections[current]).append(line)
    return header, sections


def _link_label(url: str) -> str:
    host = re.sub(r"^(https?://)?(www\.)?", "", url, flags=re.IGNORECASE).split("/")[0].lower()
    names = {
        "linkedin.com": "LinkedIn",
        "github.com": "GitHub",
        "gitlab.com": "GitLab",
        "xing.com": "XING",
    }
    return names.get(host, host)


def _normalise_url(url: str) -> str:
    return url if url.lower().startswith("http") else f"https://{url.removeprefix('www.')}"


def _clean_name(line: str) -> str:
    """A header line is a name only if it looks like one; free text yields its leading name or nothing."""
    line = line.strip()
    if len(line) <= 50 and "@" not in line and not re.search(r"\d", line):
        return line
    match = re.match(r"(?:(?:Dr|Prof)\.?\s+)?[A-ZÄÖÜ][\w'’-]*(?:\s+[A-ZÄÖÜ][\w'’-]*){1,3}", line)
    return match.group().strip() if match else ""


def parse_contact(header: list[str]) -> Contact:
    contact = Contact(full_name=_clean_name(header[0]) if header else "")
    if header and (m := EMAIL_RE.search(header[0])):
        contact.email = m.group()
    for line in header[1:]:
        segments = [s.strip() for s in re.split(r"\s[|·•]\s", line) if s.strip()]
        for seg in segments:
            if m := EMAIL_RE.search(seg):
                contact.email = contact.email or m.group()
            elif m := DE_ADDRESS_RE.search(seg):
                contact.address = Address(
                    street=m["street"].strip(),
                    postal_code=m["zip"],
                    city=m["city"].strip(),
                    country=None,
                )
            elif m := URL_RE.fullmatch(seg):
                url = _normalise_url(m.group())
                contact.links.append(Link(label=_link_label(url), url=url))
            elif PHONE_RE.fullmatch(seg):
                contact.phone = contact.phone or seg
            elif "," in seg and len(seg) < 60 and contact.address.city is None:
                city, _, country = (p.strip() for p in seg.partition(","))
                contact.address = Address(city=city, country=country or None)
    return contact


def mask_contact(text: str) -> str:
    """Hide email, phone and street address before text goes to a remote LLM."""
    text = EMAIL_RE.sub("[EMAIL]", text)
    text = DE_ADDRESS_RE.sub(lambda m: f"[ADDRESS], {m['zip']} {m['city']}", text)
    return PHONE_RE.sub("[PHONE]", text)


def _strip_bullet(line: str) -> str:
    return BULLET_RE.sub("", line).strip()


def _split_header(header: str) -> tuple[str, str, str | None]:
    parts = [
        p.strip() for p in re.split(r"\s*[|·]\s*|,\s+|\s+(?:at|bei|@)\s+", header) if p.strip()
    ]
    title = parts[0] if parts else header
    company = parts[1] if len(parts) > 1 else ""
    location = parts[2] if len(parts) > 2 else None
    return title, company, location


@dataclass
class _Entry:
    header: str
    start: PartialDate
    end: PartialDate | None
    bullets: list[str] = field(default_factory=list)


def parse_experience(lines: list[str]) -> list[Experience]:
    entries: list[_Entry] = []
    pending: str | None = None
    current: _Entry | None = None

    for i, line in enumerate(lines):
        if BULLET_RE.match(line):
            if current:
                current.bullets.append(_strip_bullet(line))
            continue
        found = find_range(line)
        if found:
            rng, (s, e) = found
            rest = (line[:s] + line[e:]).strip(" ,;|()-–—")
            header = rest or pending
            if header:
                current = _Entry(header, rng.start, rng.end)
                entries.append(current)
                pending = None
            continue
        next_is_date = i + 1 < len(lines) and find_range(lines[i + 1]) is not None
        if current and not next_is_date:
            if current.bullets:
                current.bullets[-1] += " " + line
            else:
                current.bullets.append(line)
        else:
            pending = line

    result = []
    for n, entry in enumerate(entries, start=1):
        title, company, location = _split_header(entry.header)
        result.append(
            Experience(
                id=f"exp-{n}",
                company=company,
                title=title,
                location=location,
                start=entry.start,
                end=entry.end,
                bullets=[Bullet(text=b) for b in entry.bullets],
            )
        )
    return result


def parse_education(lines: list[str]) -> list[Education]:
    result: list[Education] = []
    for line in lines:
        text = _strip_bullet(line)
        rng = find_range(text)
        start = end = None
        if rng:
            (r, (s, e)) = rng
            start, end = r.start, r.end
            text = (text[:s] + text[e:]).strip(" ,;|")
        elif last := find_last_date(text):
            end = last[0]
            text = (text[: last[1][0]] + text[last[1][1] :]).strip(" ,;|")
        grade = None
        if m := GRADE_RE.search(text):
            grade = m[1]
            text = (text[: m.start()] + text[m.end() :]).strip(" ,;|")
        parts = [p.strip() for p in re.split(r",\s*|\s*\|\s*", text) if p.strip()]
        if not parts:
            continue
        if len(parts) == 1 and result and start is None and end is None:
            result[-1].notes.append(parts[0])
            continue
        deg = DEGREE_RE.match(parts[0])
        degree = deg["degree"].strip() if deg else parts[0]
        fld = (deg["field"].strip() or None) if deg else None
        result.append(
            Education(
                id=f"edu-{len(result) + 1}",
                institution=parts[1] if len(parts) > 1 else "",
                degree=degree,
                field=fld,
                start=start,
                end=end,
                grade=grade,
            )
        )
    return result


def _split_outside_parens(text: str) -> list[str]:
    parts, depth, buf = [], 0, ""
    for ch in text:
        depth += ch == "("
        depth -= ch == ")"
        if ch in ",;" and depth <= 0:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    return [p.strip() for p in parts if p.strip()]


def parse_skills(lines: list[str]) -> list[Skill]:
    skills: list[Skill] = []
    for line in lines:
        text = _strip_bullet(line)
        category = None
        if ":" in text and len(text.split(":", 1)[0]) < 30:
            category, _, text = text.partition(":")
            category = category.strip() or None
        skills.extend(Skill(name=name, category=category) for name in _split_outside_parens(text))
    return skills


def parse_languages(lines: list[str]) -> list[LanguageSkill]:
    result = []
    for item in _split_outside_parens(" , ".join(_strip_bullet(line) for line in lines)):
        m = re.fullmatch(r"(?P<l>[^()\-:–]+?)\s*(?:[(:\-–]\s*(?P<lv>[^)]+?)\)?)?", item)
        if not m:
            continue
        level = (m["lv"] or "").strip()
        if level.casefold() in NATIVE_WORDS:
            level = "native"
        result.append(LanguageSkill(language=m["l"].strip(), level=level))
    return result


def parse_certifications(lines: list[str]) -> list[Certification]:
    result: list[Certification] = []
    for line in lines:
        text = _strip_bullet(line)
        found = find_last_date(text)
        date = None
        if found:
            date = found[0]
            text = (text[: found[1][0]] + text[found[1][1] :]).strip(" ,;|")
        issuer = None
        if m := re.search(r"\(([^)]+)\)\s*$", text):
            issuer, text = m[1].strip(), text[: m.start()].strip(" ,;|")
        if text:
            result.append(
                Certification(id=f"cert-{len(result) + 1}", name=text, issuer=issuer, date=date)
            )
    return result


def parse_projects(lines: list[str]) -> list[Project]:
    result: list[Project] = []
    for line in lines:
        text = _strip_bullet(line)
        name, _, description = text.partition(":")
        technologies: list[str] = []
        if m := re.search(r"\(([^)]+)\)\s*$", name):
            technologies = [t.strip() for t in m[1].split(",") if t.strip()]
            name = name[: m.start()]
        if name.strip():
            result.append(
                Project(
                    id=f"proj-{len(result) + 1}",
                    name=name.strip(),
                    description=description.strip(),
                    technologies=technologies,
                )
            )
    return result


def parse_interests(lines: list[str]) -> list[str]:
    return [i for line in lines for i in _split_outside_parens(_strip_bullet(line))]


def parse_with_rules(text: str) -> Profile:
    header, sections = split_sections(text)
    return Profile(
        contact=parse_contact(header),
        summary=" ".join(sections["summary"]) if sections.get("summary") else None,
        experience=parse_experience(sections.get("experience", [])),
        education=parse_education(sections.get("education", [])),
        projects=parse_projects(sections.get("projects", [])),
        skills=parse_skills(sections.get("skills", [])),
        certifications=parse_certifications(sections.get("certifications", [])),
        languages=parse_languages(sections.get("languages", [])),
        interests=parse_interests(sections.get("interests", [])),
    )
