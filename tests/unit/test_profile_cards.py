from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

FIX = Path(__file__).parent.parent / "fixtures"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    store = ProfileStore(settings.profile_dir)
    profile = parse_with_rules((FIX / "cv_en.txt").read_text(encoding="utf-8"))
    profile = set_value(
        profile,
        "experience[exp-1].bullets",
        '[{"text": "Cut report time", "metrics": ["6 h to 1 h"]}, {"text": "Built dashboards"}]',
    )
    store.save(profile)
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        c.store = store  # type: ignore[attr-defined]
        yield c


def saved(client: TestClient):  # type: ignore[no-untyped-def]
    return client.store.load()  # type: ignore[attr-defined]


def test_each_card_has_one_edit_and_one_delete_icon(client: TestClient) -> None:
    page = client.get("/profile").text
    assert "/profile/edit?path=" not in page  # no edit link per field any more
    assert 'href="/profile/edit-card?path=experience%5Bexp-1%5D"' in page
    assert page.count('aria-label="Delete ') == page.count("data-confirm=")
    assert 'href="/profile/edit-card?path=extras"' in page
    assert 'href="/profile/edit-card?path=preferences"' in page


def test_cards_show_bullets_with_numbers_and_all_fields(client: TestClient) -> None:
    store = client.store  # type: ignore[attr-defined]
    profile = set_value(store.load(), "projects", "[]")
    from tailrd.profile.edit import add_item

    profile = add_item(
        profile,
        "projects",
        {
            "name": "Tracker",
            "url": "https://example.com/t",
            "bullets": [{"text": "Ran daily", "metrics": ["12 users"]}],
        },
    )
    store.save(profile)
    page = client.get("/profile").text
    assert "Cut report time (6 h to 1 h)" in page and "Built dashboards" in page
    assert "https://example.com/t" in page and "Ran daily (12 users)" in page
    assert "Years of use" in page and "Relocation" in page and "EU work permit" in page
    assert "Gender" in page and "Sexual orientation" in page and "Disability" in page
    assert "Veteran status" in page
    assert "Race / ethnicity" in page
    assert "Number of children" in page


def test_edit_personal_card_includes_gender_orientation_and_disability(client: TestClient) -> None:
    form = client.get("/profile/edit-card", params={"path": "personal"}).text
    assert 'name="gender"' in form
    assert 'name="sexual_orientation"' in form
    assert 'name="disability"' in form
    assert 'name="veteran_status"' in form
    assert 'name="race"' in form
    assert 'name="children_count"' in form
    done = client.post(
        "/profile/edit-card",
        data={
            "path": "personal",
            "birth_date": "",
            "birth_place": "",
            "nationality": "",
            "marital_status": "",
            "gender": "Male",
            "sexual_orientation": "Prefer not to say",
            "disability": "No, I do not have a disability",
            "veteran_status": "I am not a protected veteran",
            "race": "Asian (Not Hispanic or Latino)",
            "children_count": "2",
        },
    )
    assert done.status_code == 200
    pe = saved(client).personal
    assert pe.gender == "Male"
    assert pe.sexual_orientation == "Prefer not to say"
    assert pe.disability == "No, I do not have a disability"
    assert pe.veteran_status == "I am not a protected veteran"
    assert pe.race == "Asian (Not Hispanic or Latino)"
    assert pe.children_count == "2"
    page = client.get("/profile").text
    assert "No, I do not have a disability" in page
    assert "I am not a protected veteran" in page
    assert "Asian (Not Hispanic or Latino)" in page


def test_edit_a_whole_experience_card(client: TestClient) -> None:
    form = client.get("/profile/edit-card", params={"path": "experience[exp-1]"}).text
    assert (
        'name="company"' in form
        and 'name="start.year"' in form
        and "Cut report time | 6 h to 1 h" in form
    )
    done = client.post(
        "/profile/edit-card",
        data={
            "path": "experience[exp-1]",
            "company": "BrightMart Group",
            "title": "Senior Analyst",
            "location": "Leeds",
            "start.year": "2022",
            "start.month": "3",
            "end.year": "",
            "end.month": "",
            "technologies": "SQL, Python",
            "bullets": "Cut report time | 6 h to 1 h; 83 percent\nLed the dashboard rollout",
        },
    )
    assert done.status_code == 200 and "Saved Senior Analyst" in done.text
    exp = saved(client).experience[0]
    assert (exp.company, exp.title, exp.location, exp.technologies) == (
        "BrightMart Group", "Senior Analyst", "Leeds", ["SQL", "Python"],
    )  # fmt: skip
    assert exp.end is None and exp.start.year == 2022 and exp.start.month == 3
    assert exp.bullets[0].metrics == ["6 h to 1 h", "83 percent"] and exp.bullets[1].metrics == []


def test_edit_errors_keep_what_was_typed(client: TestClient) -> None:
    r = client.post(
        "/profile/edit-card",
        data={"path": "experience[exp-1]", "company": "", "title": "X", "start.year": "2022"},
    )
    assert r.status_code == 422 and "Company&#39; is required" in r.text and 'value="X"' in r.text
    r = client.post(
        "/profile/edit-card",
        data={"path": "experience[exp-1]", "company": "A", "title": "X", "start.year": "1800"},
    )
    assert r.status_code == 422 and "valid year" in r.text
    assert saved(client).experience[0].company != "A"


def test_relocation_and_eu_work_permit_are_dropdowns(client: TestClient) -> None:
    page = client.get("/profile/edit-card", params={"path": "extras"}).text
    assert '<select id="f-1" name="eu_work_permit"' in page and "EU Blue Card" in page
    assert 'name="relocation"' in page and "Open to relocation within the EU" in page
    ok = client.post(
        "/profile/edit-card",
        data={
            "path": "extras", "eu_work_permit": "EU Blue Card",
            "relocation": "Open to relocation within the EU", "notice_period": "3 months",
        },
    )  # fmt: skip
    assert ok.status_code == 200
    x = saved(client).extras
    assert (x.eu_work_permit, x.relocation, x.notice_period) == (
        "EU Blue Card", "Open to relocation within the EU", "3 months",
    )  # fmt: skip
    bad = client.post("/profile/edit-card", data={"path": "extras", "relocation": "maybe"})
    assert bad.status_code == 422 and "Choose one of the listed values" in bad.text


def test_a_custom_stored_choice_stays_selectable(client: TestClient) -> None:
    client.store.save(set_value(saved(client), "extras.relocation", "Only Bavaria"))  # type: ignore[attr-defined]
    page = client.get("/profile/edit-card", params={"path": "extras"}).text
    assert '<option value="Only Bavaria" selected>' in page
    ok = client.post("/profile/edit-card", data={"path": "extras", "relocation": "Only Bavaria"})
    assert ok.status_code == 200 and saved(client).extras.relocation == "Only Bavaria"


def test_preferences_offer_layouts_and_languages(client: TestClient) -> None:
    page = client.get("/profile/edit-card", params={"path": "preferences"}).text
    assert 'name="preferred_language"' in page and ">German</option>" in page
    assert 'value="international_en"' in page and "Choose by language" in page
    ok = client.post(
        "/profile/edit-card",
        data={
            "path": "preferences", "preferred_language": "de",
            "preferred_layout": "ats_safe", "default_place": "Leeds",
        },
    )  # fmt: skip
    assert ok.status_code == 200
    p = saved(client).preferences
    assert (p.preferred_language, p.preferred_layout, p.default_place) == (
        "de",
        "ats_safe",
        "Leeds",
    )


def test_skill_summary_interest_and_link_cards_save(client: TestClient) -> None:
    ok = client.post(
        "/profile/edit-card",
        data={
            "path": "skills[0]",
            "name": "Python",
            "category": "Languages",
            "level": "Expert",
            "years": "6,5",
        },
    )
    assert ok.status_code == 200 and saved(client).skills[0].years == 6.5
    client.post(
        "/profile/edit-card", data={"path": "summary", "summary": "x", "__value__": "New summary"}
    )
    assert saved(client).summary == "New summary"
    assert client.post("/profile/edit-card", data={"path": "nonsense"}).status_code == 400
    assert (
        client.post(
            "/profile/edit-card", data={"path": "skills[0]", "name": "P", "years": "many"}
        ).status_code
        == 422
    )


def test_delete_a_card_still_works(client: TestClient) -> None:
    before = len(saved(client).experience)
    client.post("/profile/delete", data={"path": "experience[exp-1]"})
    assert len(saved(client).experience) == before - 1


def test_references_add_view_edit_and_delete(client: TestClient) -> None:
    profile_page = client.get("/profile").text
    assert 'id="row-references"' in profile_page
    assert 'href="/profile/add/references"' in profile_page

    add_page = client.get("/profile/add/references").text
    for label in ("Full name", "Working relationship", "Contact number", "Email"):
        assert label in add_page

    added = client.post(
        "/profile/add/references",
        data={
            "name": "Dr. Maya Lin",
            "relationship": "Former manager at BrightMart",
            "phone": "+44 7700 900456",
            "email": "maya.lin@example.com",
            "e1__name": "Thomas Weber",
            "e1__relationship": "Thesis supervisor",
            "e1__phone": "+49 170 1234567",
            "e1__email": "t.weber@example.de",
        },
    )
    assert added.status_code == 200
    assert "Dr. Maya Lin" in added.text and "Former manager at BrightMart" in added.text
    assert "+44 7700 900456" in added.text and "maya.lin@example.com" in added.text
    refs = saved(client).references
    assert [r.id for r in refs] == ["ref-1", "ref-2"]
    assert refs[0].name == "Dr. Maya Lin" and refs[1].name == "Thomas Weber"

    edited = client.post(
        "/profile/edit-card",
        data={
            "path": "references[ref-1]",
            "name": "Dr. Maya Lin",
            "relationship": "VP of Analytics at BrightMart",
            "phone": "+44 7700 900999",
            "email": "maya.lin@example.com",
        },
    )
    assert edited.status_code == 200
    assert saved(client).references[0].relationship == "VP of Analytics at BrightMart"
    assert saved(client).references[0].phone == "+44 7700 900999"

    client.post("/profile/delete", data={"path": "references[ref-2]"})
    assert [r.id for r in saved(client).references] == ["ref-1"]


def test_personal_pronouns_select_and_save(client: TestClient) -> None:
    page = client.get("/profile/edit-card", params={"path": "personal"}).text
    assert 'name="pronouns"' in page and ">He/Him</option>" in page
    ok = client.post(
        "/profile/edit-card",
        data={"path": "personal", "pronouns": "He/Him"},
    )
    assert ok.status_code == 200
    assert saved(client).personal.pronouns == "He/Him"
    assert "He/Him" in client.get("/profile").text
