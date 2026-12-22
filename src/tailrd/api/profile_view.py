"""View models and form specs for the profile pages."""

from __future__ import annotations

from dataclasses import dataclass, field

from tailrd.errors import ProfileValidationError
from tailrd.models.profile import Bullet, PartialDate, Profile
from tailrd.profile import choices as ch

DATE_FIELDS = ("start", "end", "date")


@dataclass(frozen=True)
class Row:
    label: str
    value: str
    items: list[str] | None = None  # shown as a list when set


@dataclass
class Card:
    title: str
    rows: list[Row] = field(default_factory=list)
    delete_path: str | None = None
    edit_path: str | None = None


@dataclass
class Section:
    key: str
    title: str
    cards: list[Card] = field(default_factory=list)
    add_path: str | None = None
    item_label: str = ""  # set for list-like sections: shown as one table row per entry


ADD_TITLES = {
    "experience": "Add experience",
    "education": "Add education",
    "projects": "Add project",
    "skills": "Add skill",
    "certifications": "Add certification",
    "languages": "Add language",
    "interests": "Add interest",
    "references": "Add reference",
    "contact.links": "Add link",
}


def is_date_path(path: str) -> bool:
    return path.rsplit(".", 1)[-1] in DATE_FIELDS


def date_to_json(year: str, month: str) -> str:
    """Year and month form inputs to the JSON that set_value understands."""
    year, month = year.strip(), month.strip()
    if not year:
        if month:
            raise ProfileValidationError("Enter a year as well as the month.")
        return "null"
    try:
        PartialDate(year=int(year), month=int(month) if month else None)
    except ValueError as exc:
        raise ProfileValidationError("Enter a valid year (1950-2100) and month (1-12).") from exc
    return f'{{"year": {int(year)}, "month": {int(month) if month else "null"}}}'


def _fmt_date(d: PartialDate | None, open_end: bool = False) -> str:
    if d is None:
        return "present" if open_end else "-"
    return f"{d.month:02d}/{d.year}" if d.month else str(d.year)


def _opt(value: object) -> str:
    return str(value) if value not in (None, "") else "-"


def build_sections(p: Profile) -> list[Section]:
    c = p.contact
    sections = [
        Section("contact", "Contact", [Card("Contact details", [
            Row("First name", _opt(c.first_name)),
            Row("Last name", _opt(c.last_name)),
            Row("Email", _opt(c.email)),
            Row("Phone", _opt(c.phone)),
            Row("Street", _opt(c.address.street)),
            Row("Postal code", _opt(c.address.postal_code)),
            Row("City", _opt(c.address.city)),
            Row("Country", _opt(c.address.country)),
        ], edit_path="contact")]),
        Section("links", "Links", [
            Card(link.label, [Row("Label", link.label), Row("Address", link.url)],
                 f"contact.links[{i}]", f"contact.links[{i}]")
            for i, link in enumerate(c.links)
        ], "contact.links", "Link"),
        Section("summary", "Summary", [Card("Summary", [Row("Text", _opt(p.summary))], edit_path="summary")]),
    ]  # fmt: skip

    exp_cards = []
    for e in p.experience:
        k = f"experience[{e.id}]"
        rows = [
            Row("Company", e.company),
            Row("Job title", e.title),
            Row("Location", _opt(e.location)),
            Row("Period", f"{_fmt_date(e.start)} to {_fmt_date(e.end, True)}"),
            Row("Include in CV", dict(ch.EXPERIENCE_INCLUDE).get(e.include, e.include)),
            Row("Technologies", _opt(", ".join(e.technologies))),
            Row("Achievements", "-" if not e.bullets else "", _bullets(e.bullets)),
        ]
        exp_cards.append(Card(f"{e.title}, {e.company}", rows, k, k))
    sections.append(Section("experience", "Experience", exp_cards, "experience"))

    edu_cards = []
    for d in p.education:
        k = f"education[{d.id}]"
        edu_cards.append(Card(f"{d.degree}, {d.institution}", [
            Row("Institution", d.institution),
            Row("Degree", d.degree),
            Row("Field", _opt(d.field)),
            Row("Period", f"{_fmt_date(d.start)} to {_fmt_date(d.end)}"),
            Row("Grade", _opt(d.grade)),
            Row("Notes", "-" if not d.notes else "", list(d.notes)),
        ], k, k))  # fmt: skip
    sections.append(Section("education", "Education", edu_cards, "education"))

    proj_cards = []
    for pr in p.projects:
        k = f"projects[{pr.id}]"
        proj_cards.append(Card(pr.name, [
            Row("Name", pr.name),
            Row("Description", _opt(pr.description)),
            Row("Link", _opt(pr.url)),
            Row("Technologies", _opt(", ".join(pr.technologies))),
            Row("Results", "-" if not pr.bullets else "", _bullets(pr.bullets)),
        ], k, k))  # fmt: skip
    sections.append(Section("projects", "Projects", proj_cards, "projects"))

    sections.append(Section("skills", "Skills", [
        Card(s.name, [Row("Category", _opt(s.category)), Row("Level", _opt(s.level)),
                      Row("Years of use", _opt(f"{s.years:g}" if s.years else None))],
             f"skills[{i}]", f"skills[{i}]")
        for i, s in enumerate(p.skills)
    ], "skills", "Skill"))  # fmt: skip
    sections.append(Section("certifications", "Certifications", [
        Card(x.name, [Row("Issuer", _opt(x.issuer)), Row("Date", _fmt_date(x.date))],
             f"certifications[{x.id}]", f"certifications[{x.id}]")
        for x in p.certifications
    ], "certifications", "Certification"))  # fmt: skip
    sections.append(Section("languages", "Languages", [
        Card(x.language, [Row("Level", x.level)], f"languages[{i}]", f"languages[{i}]")
        for i, x in enumerate(p.languages)
    ], "languages", "Language"))  # fmt: skip
    sections.append(Section("interests", "Interests", [
        Card(text, [Row("Interest", text)], f"interests[{i}]", f"interests[{i}]")
        for i, text in enumerate(p.interests)
    ], "interests", "Interest"))  # fmt: skip
    sections.append(Section("references", "References", [
        Card(
            r.name,
            [
                Row("Working relationship", _opt(r.relationship)),
                Row("Contact number", _opt(r.phone)),
                Row("Email", _opt(r.email)),
            ],
            f"references[{r.id}]",
            f"references[{r.id}]",
        )
        for r in p.references
    ], "references", "Reference"))  # fmt: skip

    x = p.extras
    sections.append(Section("extras", "Application details", [Card("Application details", [
        Row("EU work permit", _opt(x.eu_work_permit)),
        Row("Work authorization", _opt(x.work_authorization)),
        Row("Relocation", _opt(x.relocation)),
        Row("Onsite / hybrid", _opt(x.work_mode)),
        Row("Location", _opt(x.location)),
        Row("Notice period", _opt(x.notice_period)),
        Row("Earliest start", _opt(x.earliest_start)),
        Row("Salary expectation", _opt(x.salary_expectation)),
        Row("Salary rule", _opt(x.salary_rule)),
        Row("Permit valid until", _opt(x.permit_expires_on)),
        Row("Visa sponsorship needed", _opt(x.future_sponsorship)),
        Row("Talent pool consent", _opt(x.consent_talent_pool)),
        Row("Newsletter consent", _opt(x.consent_marketing)),
        Row("Automated screening consent", _opt(x.consent_automated_screening)),
    ], edit_path="extras")]))  # fmt: skip

    pe, pf = p.personal, p.preferences
    sections.append(Section("personal", "Personal details (optional, left out of your CV by default)", [Card("Personal", [
        Row("Date of birth", _opt(pe.birth_date)),
        Row("Place of birth", _opt(pe.birth_place)),
        Row("Nationality", _opt(pe.nationality)),
        Row("Marital status", _opt(pe.marital_status)),
        Row("Gender", _opt(pe.gender)),
        Row("Pronouns", _opt(pe.pronouns)),
        Row("Sexual orientation", _opt(pe.sexual_orientation)),
        Row("Disability", _opt(pe.disability)),
        Row("Veteran status", _opt(pe.veteran_status)),
        Row("Race / ethnicity", _opt(pe.race)),
        Row("Number of children", _opt(pe.children_count)),
    ], edit_path="personal")]))  # fmt: skip
    sections.append(Section("preferences", "Preferences", [Card("Preferences", [
        Row("Preferred language", dict(ch.LANGUAGE_PREFERENCE).get(pf.preferred_language, pf.preferred_language)),
        Row("Preferred CV layout", _opt(pf.preferred_layout) if pf.preferred_layout else "Chosen by language"),
        Row("Place for the date line", _opt(pf.default_place)),
    ], edit_path="preferences")]))  # fmt: skip
    return sections


def _bullets(bullets: list[Bullet]) -> list[str]:
    return [b.text + (f" ({'; '.join(b.metrics)})" if b.metrics else "") for b in bullets]
