"""One edit form per profile card: field specs, reading values from the profile, parsing the form."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tailrd.errors import ProfileValidationError
from tailrd.models.profile import PartialDate
from tailrd.profile import choices as ch
from tailrd.profile.edit import VALUE_KEY

Kind = str  # text | textarea | csv | lines | bullets | number | select | date | date_iso


@dataclass(frozen=True)
class CardField:
    name: str  # dotted path inside the item; for plain-value items VALUE_KEY
    label: str
    kind: Kind = "text"
    required: bool = False
    hint: str = ""
    options: tuple[tuple[str, str], ...] = ()  # (value, label) for select
    empty: Any = None  # what an empty input stores


def _opts(values: list[str]) -> tuple[tuple[str, str], ...]:
    return tuple((v, v) for v in values)


BULLET_HINT = (
    "One per line. Add your own numbers after a bar, for example: "
    "Cut the load time | 1.8 s to 0.4 s"
)

_KINDS: dict[str, tuple[CardField, ...]] = {
    "experience": (
        CardField("company", "Company", required=True),
        CardField("title", "Job title", required=True),
        CardField("location", "Location"),
        CardField("start", "Start", "date", True, hint="Year and, if you know it, month."),
        CardField("end", "End", "date", hint="Leave empty if this is your current job."),
        CardField(
            "include",
            "Include in CV",
            "select",
            options=tuple(ch.EXPERIENCE_INCLUDE),
            empty="always",
            hint="Choose 'Only if relevant to the job' to leave this role off CVs where it does not help.",
        ),
        CardField("technologies", "Technologies", "csv", hint="Separate with commas."),
        CardField("bullets", "Achievements and responsibilities", "bullets", hint=BULLET_HINT),
    ),
    "education": (
        CardField("institution", "Institution", required=True),
        CardField("degree", "Degree", required=True),
        CardField("field", "Field of study"),
        CardField("start", "Start", "date"),
        CardField("end", "End", "date"),
        CardField("grade", "Grade"),
        CardField("notes", "Notes", "lines", hint="One per line, for example a thesis topic."),
    ),
    "projects": (
        CardField("name", "Project name", required=True),
        CardField("description", "Description", "textarea", empty=""),
        CardField("url", "Link", hint="For example the repository or the live site."),
        CardField("technologies", "Technologies", "csv", hint="Separate with commas."),
        CardField("bullets", "Results", "bullets", hint=BULLET_HINT),
    ),
    "skills": (
        CardField("name", "Skill", required=True),
        CardField("category", "Category", hint="For example Languages, Tools, Cloud."),
        CardField("level", "Level", "select", options=_opts(ch.SKILL_LEVEL)),
        CardField("years", "Years of use", "number"),
    ),
    "certifications": (
        CardField("name", "Name", required=True),
        CardField("issuer", "Issuer"),
        CardField("date", "Date", "date"),
    ),
    "languages": (
        CardField("language", "Language", required=True),
        CardField("level", "Level", "select", True, options=_opts(ch.LANGUAGE_LEVEL)),
    ),
    "interests": (CardField(VALUE_KEY, "Interest", required=True),),
    "references": (
        CardField("name", "Full name", required=True),
        CardField(
            "relationship",
            "Working relationship",
            hint="For example: Former manager at Acme GmbH, or Thesis supervisor.",
        ),
        CardField(
            "phone",
            "Contact number",
            hint="Stays on this computer; never sent to an AI model.",
        ),
        CardField(
            "email",
            "Email",
            hint="Stays on this computer; never sent to an AI model.",
        ),
    ),
    "links": (
        CardField("label", "Label", required=True, hint="For example LinkedIn."),
        CardField("url", "Address", required=True),
    ),
    "contact": (
        CardField("first_name", "First name", empty=""),
        CardField("last_name", "Last name", empty=""),
        CardField("email", "Email"),
        CardField("phone", "Phone"),
        CardField("address.street", "Street"),
        CardField("address.postal_code", "Postal code"),
        CardField("address.city", "City"),
        CardField("address.country", "Country"),
    ),
    "summary": (CardField(VALUE_KEY, "Summary", "textarea"),),
    "extras": (
        CardField("eu_work_permit", "EU work permit", "select", options=_opts(ch.WORK_PERMIT)),
        CardField(
            "work_authorization", "Work authorization (details)", hint="Optional extra words."
        ),
        CardField("relocation", "Relocation", "select", options=_opts(ch.RELOCATION)),
        CardField("work_mode", "Onsite / hybrid preference", "select", options=_opts(ch.WORK_MODE)),
        CardField("location", "Where you live now"),
        CardField("notice_period", "Notice period", "select", options=_opts(ch.NOTICE_PERIOD)),
        CardField("earliest_start", "Earliest start", hint="For example 1 March 2027."),
        CardField("salary_expectation", "Salary expectation", hint="Stays on this computer."),
        CardField(
            "salary_rule",
            "Salary rule",
            hint="How to pick the number, for example: bottom of the published range if it is "
            "above 50,000 EUR, otherwise 50,000 EUR. Stays on this computer.",
        ),
        CardField("permit_expires_on", "Permit valid until", "date_iso"),
        CardField(
            "future_sponsorship", "Visa sponsorship needed", "select", options=_opts(ch.SPONSORSHIP)
        ),
        CardField(
            "consent_talent_pool",
            "Keep my data for other jobs (talent pool)",
            "select",
            options=_opts(ch.CONSENT),
        ),
        CardField(
            "consent_marketing", "Job alerts and newsletters", "select", options=_opts(ch.CONSENT)
        ),
        CardField(
            "consent_automated_screening",
            "Automated or AI screening of my application",
            "select",
            options=_opts(ch.CONSENT),
        ),
    ),
    "personal": (
        CardField("birth_date", "Date of birth", "date_iso"),
        CardField("birth_place", "Place of birth"),
        CardField("nationality", "Nationality"),
        CardField("marital_status", "Marital status", "select", options=_opts(ch.MARITAL_STATUS)),
        CardField("gender", "Gender", "select", options=_opts(ch.GENDER)),
        CardField("pronouns", "Pronouns", "select", options=_opts(ch.PRONOUNS)),
        CardField(
            "sexual_orientation",
            "Sexual orientation",
            "select",
            options=_opts(ch.SEXUAL_ORIENTATION),
        ),
        CardField("disability", "Disability", "select", options=_opts(ch.DISABILITY)),
        CardField("veteran_status", "Veteran status", "select", options=_opts(ch.VETERAN_STATUS)),
        CardField("race", "Race / ethnicity", "select", options=tuple(ch.RACE)),
        CardField(
            "children_count",
            "Number of children",
            hint="Optional, for example 0, 1, 2.",
        ),
    ),
    "preferences": (
        CardField(
            "preferred_language",
            "Preferred language",
            "select",
            True,
            options=tuple(ch.LANGUAGE_PREFERENCE),
        ),
        CardField("preferred_layout", "Preferred CV layout", "select"),  # options added per request
        CardField("default_place", "Place for the date line", hint="For example your city."),
    ),
}

_ITEM = re.compile(
    r"^(experience|education|projects|certifications|skills|languages|interests|references)\["
)
_SINGLE = ("contact", "summary", "extras", "personal", "preferences")


def card_kind(path: str) -> str:
    if path.startswith("contact.links["):
        return "links"
    m = _ITEM.match(path)
    if m:
        return m.group(1)
    if path in _SINGLE:
        return path
    raise ProfileValidationError("This card cannot be edited.")


def fields_for(
    kind: str,
    *,
    layouts: list[tuple[str, str]] | None = None,
    current: Mapping[str, Any] | None = None,
) -> list[CardField]:
    """Field specs; a stored value outside the fixed choices stays selectable."""
    out: list[CardField] = []
    for f in _KINDS[kind]:
        if kind == "preferences" and f.name == "preferred_layout":
            f = CardField(f.name, f.label, "select", options=tuple(layouts or ()),
                          hint="Empty: Tailrd picks by language.")  # fmt: skip
        if f.kind == "select" and current is not None:
            now = current.get(f.name)
            if now and now not in {v for v, _ in f.options}:
                f = CardField(f.name, f.label, "select", f.required, f.hint,
                              (*f.options, (str(now), str(now))), f.empty)  # fmt: skip
        out.append(f)
    return out


def _date_parts(value: Any) -> tuple[str, str]:
    if isinstance(value, dict):
        return str(value.get("year") or ""), str(value.get("month") or "")
    return "", ""


def display_values(fields: list[CardField], item: Any) -> dict[str, str]:
    """Form input values for the current state of an item."""
    out: dict[str, str] = {}
    for f in fields:
        value = item if f.name == VALUE_KEY else _dig(item, f.name)
        if f.kind == "date":
            out[f"{f.name}.year"], out[f"{f.name}.month"] = _date_parts(value)
        elif f.kind == "csv":
            out[f.name] = ", ".join(map(str, value or []))
        elif f.kind == "lines":
            out[f.name] = "\n".join(map(str, value or []))
        elif f.kind == "bullets":
            out[f.name] = "\n".join(
                b["text"] + (" | " + "; ".join(b["metrics"]) if b.get("metrics") else "")
                for b in value or []
            )
        else:
            out[f.name] = "" if value is None else str(value)
    return out


def _dig(item: Any, dotted: str) -> Any:
    node = item
    for part in dotted.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def form_values(fields: list[CardField], form: Mapping[str, Any]) -> dict[str, str]:
    """The raw submitted strings, to show again after an error."""
    out: dict[str, str] = {}
    for f in fields:
        names = [f"{f.name}.year", f"{f.name}.month"] if f.kind == "date" else [f.name]
        for n in names:
            out[n] = str(form.get(n) or "")
    return out


def parse_form(fields: list[CardField], raw: Mapping[str, str]) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    for f in fields:
        updates[f.name] = _parse_one(f, raw)
    return updates


def is_blank(fields: list[CardField], raw: Mapping[str, str]) -> bool:
    """True when nothing was typed (a select always has a value, so it does not count)."""
    chosen = {f.name for f in fields if f.kind == "select"}
    return not any(v.strip() for k, v in raw.items() if k not in chosen)


def _parse_one(f: CardField, raw: Mapping[str, str]) -> Any:
    if f.kind == "date":
        return _parse_date(f, raw.get(f"{f.name}.year", ""), raw.get(f"{f.name}.month", ""))
    text = (raw.get(f.name) or "").strip()
    if f.required and not text:
        raise ProfileValidationError(f"'{f.label}' is required.")
    if f.kind == "csv":
        return [t.strip() for t in text.split(",") if t.strip()]
    if f.kind == "lines":
        return [ln.strip() for ln in text.splitlines() if ln.strip()]
    if f.kind == "bullets":
        return parse_bullets(text)
    if f.kind == "number":
        if not text:
            return None
        try:
            return float(text.replace(",", "."))
        except ValueError as exc:
            raise ProfileValidationError(f"'{f.label}' must be a number.") from exc
    if f.kind == "select" and text and f.options and text not in {v for v, _ in f.options}:
        raise ProfileValidationError(f"Choose one of the listed values for '{f.label}'.")
    return text if text else f.empty


def _bullet(line: str) -> dict[str, Any]:
    body, _, metrics = line.partition("|")
    return {
        "text": body.strip(),
        "metrics": [m.strip() for m in metrics.split(";") if m.strip()],
    }


def parse_bullets(text: str) -> list[dict[str, Any]]:
    """Bullet lines as typed in a form: 'text | metric; metric'."""
    return [_bullet(ln) for ln in text.splitlines() if ln.partition("|")[0].strip()]


def _parse_date(f: CardField, year: str, month: str) -> dict[str, Any] | None:
    year, month = year.strip(), month.strip()
    if not year:
        if month:
            raise ProfileValidationError(f"Enter a year as well as the month for '{f.label}'.")
        if f.required:
            raise ProfileValidationError(f"'{f.label}' is required.")
        return None
    try:
        PartialDate(year=int(year), month=int(month) if month else None)
    except ValueError as exc:
        raise ProfileValidationError(
            f"'{f.label}': enter a valid year (1950-2100) and month (1-12)."
        ) from exc
    return {"year": int(year), "month": int(month) if month else None}
