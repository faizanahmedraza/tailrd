from pathlib import Path

import pytest

from tailrd.api.review_form import apply_review, review_sections
from tailrd.errors import ProfileValidationError
from tailrd.models.profile import Profile
from tailrd.profile.edit import add_item, set_value

SAMPLE = Path(__file__).parent.parent.parent / "samples" / "profile.sample.json"
LAYOUTS = [("international_en", "International")]


def rich_profile() -> Profile:
    p = Profile.model_validate_json(SAMPLE.read_text(encoding="utf-8"))
    p = add_item(
        p,
        "projects",
        {"name": "Dash", "description": "A board", "technologies": ["Rust"],
         "bullets": [{"text": "Shipped it", "metrics": ["40 users"]}]},
    )  # fmt: skip
    p = add_item(p, "contact.links", {"label": "Site", "url": "https://example.org"})
    p = set_value(p, "experience[exp-1].end", '{"year": 2024, "month": 5}')
    p = set_value(p, "personal.birth_date", "1990-01-31")
    p = set_value(p, "extras.relocation", "Open to relocation")
    p = set_value(p, "skills[0].years", "6")
    return p


def as_form(profile: Profile) -> dict[str, str]:
    """What the browser sends when nothing was touched."""
    return {
        f"{e.prefix}{name}": value
        for s in review_sections(profile, LAYOUTS)
        for e in s.entries
        for name, value in e.vals.items()
    }


def test_every_section_and_property_is_in_the_form() -> None:
    sections = {s.key: s for s in review_sections(rich_profile(), LAYOUTS)}
    assert list(sections) == [
        "contact", "links", "summary", "experience", "education", "projects", "skills",
        "certifications", "languages", "interests", "references", "extras", "personal",
        "preferences",
    ]  # fmt: skip
    exp = sections["experience"].entries[0].vals
    assert exp["end.year"] == "2024" and exp["start.month"] == "3" and "bullets" in exp
    assert sections["projects"].entries[0].vals["bullets"] == "Shipped it | 40 users"
    assert sections["skills"].entries[0].vals["years"] == "6.0"
    assert sections["personal"].entries[0].vals["birth_date"] == "1990-01-31"


def test_an_untouched_form_changes_nothing() -> None:
    p = rich_profile()
    again = apply_review(p, as_form(p), LAYOUTS)
    assert again.model_dump(exclude={"updated_at"}) == p.model_dump(exclude={"updated_at"})


def test_edits_removals_and_new_entries_are_applied() -> None:
    p = rich_profile()
    form = as_form(p)
    form["experience.0__company"] = "Renamed GmbH"
    form["projects.0__bullets"] = "Shipped it | 55 users"
    form["skills.1__delete"] = "1"
    form["skills.n0__name"] = "Zig"
    form["skills.n1__name"] = ""  # an untouched new entry is skipped
    form["interests.n0____value__"] = "Chess"
    form["references.n0__name"] = "Dr. Maya Lin"
    form["references.n0__relationship"] = "Former manager"
    form["contact__address.city"] = "Bonn"
    out = apply_review(p, form, LAYOUTS)
    assert out.experience[0].company == "Renamed GmbH"
    assert out.projects[0].bullets[0].metrics == ["55 users"]
    assert [s.name for s in out.skills][-1] == "Zig" and len(out.skills) == len(p.skills)
    assert out.skills[1].name != p.skills[1].name
    assert out.interests[-1] == "Chess" and out.contact.address.city == "Bonn"
    assert len(out.references) == 1 and out.references[0].name == "Dr. Maya Lin"
    assert out.experience[0].id == p.experience[0].id


def test_a_bad_value_names_the_entry() -> None:
    p = rich_profile()
    form = as_form(p)
    form["experience.1__start.year"] = "1800"
    with pytest.raises(ProfileValidationError, match="Experience 2"):
        apply_review(p, form, LAYOUTS)
