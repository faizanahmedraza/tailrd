"""View models and form specs for the profile pages."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from tailrd.errors import ProfileValidationError
from tailrd.models.profile import PartialDate, Profile

DATE_FIELDS = ("start", "end", "date")


@dataclass(frozen=True)
class Row:
    label: str
    value: str
    path: str | None = None  # editable when set


@dataclass
class Card:
    title: str
    rows: list[Row] = field(default_factory=list)
    delete_path: str | None = None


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
            Row("Full name", _opt(c.full_name), "contact.full_name"),
            Row("Email", _opt(c.email), "contact.email"),
            Row("Phone", _opt(c.phone), "contact.phone"),
            Row("Street", _opt(c.address.street), "contact.address.street"),
            Row("Postal code", _opt(c.address.postal_code), "contact.address.postal_code"),
            Row("City", _opt(c.address.city), "contact.address.city"),
            Row("Country", _opt(c.address.country), "contact.address.country"),
        ])]),
        Section("links", "Links", [
            Card(link.label, [Row("Label", link.label, f"contact.links[{i}].label"),
                              Row("Address", link.url, f"contact.links[{i}].url")],
                 f"contact.links[{i}]")
            for i, link in enumerate(c.links)
        ], "contact.links"),
        Section("summary", "Summary", [Card("Summary", [Row("Text", _opt(p.summary), "summary")])]),
    ]  # fmt: skip

    exp_cards = []
    for e in p.experience:
        k = f"experience[{e.id}]"
        rows = [
            Row("Company", e.company, f"{k}.company"),
            Row("Job title", e.title, f"{k}.title"),
            Row("Location", _opt(e.location), f"{k}.location"),
            Row("Start", _fmt_date(e.start), f"{k}.start"),
            Row("End", _fmt_date(e.end, True), f"{k}.end"),
        ]
        rows += [
            Row(f"Achievement {i + 1}", b.text, f"{k}.bullets[{i}].text")
            for i, b in enumerate(e.bullets)
        ]
        exp_cards.append(Card(f"{e.title}, {e.company}", rows, k))
    sections.append(Section("experience", "Experience", exp_cards, "experience"))

    edu_cards = []
    for d in p.education:
        k = f"education[{d.id}]"
        edu_cards.append(Card(f"{d.degree}, {d.institution}", [
            Row("Institution", d.institution, f"{k}.institution"),
            Row("Degree", d.degree, f"{k}.degree"),
            Row("Field", _opt(d.field), f"{k}.field"),
            Row("Start", _fmt_date(d.start), f"{k}.start"),
            Row("End", _fmt_date(d.end), f"{k}.end"),
            Row("Grade", _opt(d.grade), f"{k}.grade"),
        ], k))  # fmt: skip
    sections.append(Section("education", "Education", edu_cards, "education"))

    proj_cards = []
    for pr in p.projects:
        k = f"projects[{pr.id}]"
        proj_cards.append(Card(pr.name, [
            Row("Name", pr.name, f"{k}.name"),
            Row("Description", _opt(pr.description), f"{k}.description"),
            Row("Technologies", _opt(", ".join(pr.technologies)), f"{k}.technologies"),
        ], k))  # fmt: skip
    sections.append(Section("projects", "Projects", proj_cards, "projects"))

    sections.append(Section("skills", "Skills", [
        Card(s.name, [Row("Skill", s.name, f"skills[{i}].name"),
                      Row("Category", _opt(s.category), f"skills[{i}].category"),
                      Row("Level", _opt(s.level), f"skills[{i}].level")], f"skills[{i}]")
        for i, s in enumerate(p.skills)
    ], "skills"))  # fmt: skip
    sections.append(Section("certifications", "Certifications", [
        Card(x.name, [Row("Name", x.name, f"certifications[{x.id}].name"),
                      Row("Issuer", _opt(x.issuer), f"certifications[{x.id}].issuer"),
                      Row("Date", _fmt_date(x.date), f"certifications[{x.id}].date")],
             f"certifications[{x.id}]")
        for x in p.certifications
    ], "certifications"))  # fmt: skip
    sections.append(Section("languages", "Languages", [
        Card(x.language, [Row("Language", x.language, f"languages[{i}].language"),
                          Row("Level", x.level, f"languages[{i}].level")], f"languages[{i}]")
        for i, x in enumerate(p.languages)
    ], "languages"))  # fmt: skip
    sections.append(Section("interests", "Interests", [
        Card(text, [Row("Interest", text, f"interests[{i}]")], f"interests[{i}]")
        for i, text in enumerate(p.interests)
    ], "interests"))  # fmt: skip

    x = p.extras
    sections.append(Section("extras", "Application details", [Card("Extras", [
        Row("Work authorization", _opt(x.work_authorization), "extras.work_authorization"),
        Row("Location", _opt(x.location), "extras.location"),
        Row("Notice period", _opt(x.notice_period), "extras.notice_period"),
        Row("Salary expectation", _opt(x.salary_expectation), "extras.salary_expectation"),
        Row("Earliest start", _opt(x.earliest_start), "extras.earliest_start"),
    ])]))  # fmt: skip

    pe, pf = p.personal, p.preferences
    sections.append(Section("personal", "Personal details (optional, left out of your CV by default)", [Card("Personal", [
        Row("Birth date (YYYY-MM-DD)", _opt(pe.birth_date), "personal.birth_date"),
        Row("Birth place", _opt(pe.birth_place), "personal.birth_place"),
        Row("Nationality", _opt(pe.nationality), "personal.nationality"),
        Row("Marital status", _opt(pe.marital_status), "personal.marital_status"),
    ])]))  # fmt: skip
    sections.append(Section("preferences", "Preferences", [Card("Preferences", [
        Row("Preferred language (de, en, both)", pf.preferred_language, "preferences.preferred_language"),
        Row("Preferred layout (empty: by language)", _opt(pf.preferred_layout), "preferences.preferred_layout"),
        Row("Default place for the date line", _opt(pf.default_place), "preferences.default_place"),
    ])]))  # fmt: skip
    return sections
