"""View models and form specs for the profile pages."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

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


@dataclass(frozen=True)
class FormField:
    name: str
    label: str
    kind: str = "text"  # text | number | textarea
    required: bool = False
    hint: str = ""


@dataclass(frozen=True)
class AddSpec:
    title: str
    fields: tuple[FormField, ...]


ADD_SPECS: dict[str, AddSpec] = {
    "experience": AddSpec("Add experience", (
        FormField("company", "Company", required=True),
        FormField("title", "Job title", required=True),
        FormField("location", "Location"),
        FormField("start.year", "Start year", "number", True),
        FormField("start.month", "Start month (1-12)", "number"),
        FormField("end.year", "End year", "number", hint="Leave empty if this is your current job."),
        FormField("end.month", "End month (1-12)", "number"),
        FormField("bullets", "Achievements", "textarea", hint="One per line. Use your own numbers only."),
    )),
    "education": AddSpec("Add education", (
        FormField("institution", "Institution", required=True),
        FormField("degree", "Degree", required=True),
        FormField("field", "Field of study"),
        FormField("start.year", "Start year", "number"),
        FormField("end.year", "End year", "number"),
        FormField("grade", "Grade"),
    )),
    "projects": AddSpec("Add project", (
        FormField("name", "Project name", required=True),
        FormField("description", "Description", "textarea"),
        FormField("url", "Link", hint="For example the repository or the live site."),
        FormField("technologies", "Technologies", hint="Separate with commas."),
    )),
    "skills": AddSpec("Add skill", (
        FormField("name", "Skill", required=True),
        FormField("category", "Category"),
        FormField("level", "Level"),
    )),
    "certifications": AddSpec("Add certification", (
        FormField("name", "Name", required=True),
        FormField("issuer", "Issuer"),
        FormField("date.year", "Year", "number"),
        FormField("date.month", "Month (1-12)", "number"),
    )),
    "languages": AddSpec("Add language", (
        FormField("language", "Language", required=True),
        FormField("level", "Level", required=True, hint="For example C1, B2, native."),
    )),
    "interests": AddSpec("Add interest", (FormField("text", "Interest", required=True),)),
    "contact.links": AddSpec("Add link", (
        FormField("label", "Label", required=True, hint="For example LinkedIn."),
        FormField("url", "Address", required=True),
    )),
}  # fmt: skip


def build_item(list_path: str, form: Mapping[str, str]) -> Any:
    spec = ADD_SPECS.get(list_path)
    if spec is None:
        raise ProfileValidationError("You cannot add items here.")
    values = {f.name: (form.get(f.name) or "").strip() for f in spec.fields}
    for f in spec.fields:
        if f.required and not values[f.name]:
            raise ProfileValidationError(f"'{f.label}' is required.")
    if list_path == "interests":
        return values["text"]
    item: dict[str, Any] = {}
    for name, raw in values.items():
        if not raw:
            continue
        value: Any = raw
        if name == "bullets":
            value = [{"text": line.strip()} for line in raw.splitlines() if line.strip()]
        elif name == "technologies":
            value = [t.strip() for t in raw.split(",") if t.strip()]
        elif name.endswith((".year", ".month")):
            try:
                value = int(raw)
            except ValueError as exc:
                raise ProfileValidationError("Years and months must be numbers.") from exc
        target = item
        *parents, leaf = name.split(".")
        for p in parents:
            target = target.setdefault(p, {})
        target[leaf] = value
    return item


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
            Row("Full name", _opt(c.full_name)),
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
        ], "contact.links"),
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
    ], "skills"))  # fmt: skip
    sections.append(Section("certifications", "Certifications", [
        Card(x.name, [Row("Issuer", _opt(x.issuer)), Row("Date", _fmt_date(x.date))],
             f"certifications[{x.id}]", f"certifications[{x.id}]")
        for x in p.certifications
    ], "certifications"))  # fmt: skip
    sections.append(Section("languages", "Languages", [
        Card(x.language, [Row("Level", x.level)], f"languages[{i}]", f"languages[{i}]")
        for i, x in enumerate(p.languages)
    ], "languages"))  # fmt: skip
    sections.append(Section("interests", "Interests", [
        Card(text, [Row("Interest", text)], f"interests[{i}]", f"interests[{i}]")
        for i, text in enumerate(p.interests)
    ], "interests"))  # fmt: skip

    x = p.extras
    sections.append(Section("extras", "Application details", [Card("Application details", [
        Row("EU work permit", _opt(x.eu_work_permit)),
        Row("Work authorization", _opt(x.work_authorization)),
        Row("Relocation", _opt(x.relocation)),
        Row("Location", _opt(x.location)),
        Row("Notice period", _opt(x.notice_period)),
        Row("Earliest start", _opt(x.earliest_start)),
        Row("Salary expectation", _opt(x.salary_expectation)),
    ], edit_path="extras")]))  # fmt: skip

    pe, pf = p.personal, p.preferences
    sections.append(Section("personal", "Personal details (optional, left out of your CV by default)", [Card("Personal", [
        Row("Date of birth", _opt(pe.birth_date)),
        Row("Place of birth", _opt(pe.birth_place)),
        Row("Nationality", _opt(pe.nationality)),
        Row("Marital status", _opt(pe.marital_status)),
    ], edit_path="personal")]))  # fmt: skip
    sections.append(Section("preferences", "Preferences", [Card("Preferences", [
        Row("Preferred language", dict(ch.LANGUAGE_PREFERENCE).get(pf.preferred_language, pf.preferred_language)),
        Row("Preferred CV layout", _opt(pf.preferred_layout) if pf.preferred_layout else "Chosen by language"),
        Row("Place for the date line", _opt(pf.default_place)),
    ], edit_path="preferences")]))  # fmt: skip
    return sections


def _bullets(bullets: list[Bullet]) -> list[str]:
    return [b.text + (f" ({'; '.join(b.metrics)})" if b.metrics else "") for b in bullets]
