import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.llm.fake import FakeLlmClient

FIX = Path(__file__).parent.parent / "fixtures"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def import_en(client: TestClient) -> None:
    text = (FIX / "cv_en.txt").read_text(encoding="utf-8")
    r = client.post("/profile/import", data={"text": text})
    assert r.status_code == 200 and "Review before saving" in r.text
    pid = str(r.url).rsplit("/", 1)[-1]
    r = client.post(f"/profile/review/{pid}", data={"action": "confirm"})
    assert "Profile saved" in r.text


def test_empty_state_offers_import(client: TestClient) -> None:
    r = client.get("/profile")
    assert "No profile yet" in r.text and 'name="file"' in r.text


def test_import_review_confirm_flow(client: TestClient, tmp_path: Path) -> None:
    import_en(client)
    page = client.get("/profile").text
    assert "Alex Morgan" in page and "BrightMart Ltd" in page and "Manage profiles" in page
    assert (tmp_path / "profile" / "profile.json").is_file()


def test_review_first_import_shows_cards_and_reimport_shows_diff(client: TestClient) -> None:
    text = (FIX / "cv_en.txt").read_text(encoding="utf-8")
    r = client.post("/profile/import", data={"text": text})
    assert "BrightMart Ltd" in r.text and "+ Added" not in r.text
    import_en(client)
    r = client.post(
        "/profile/import", data={"text": (FIX / "cv_de.txt").read_text(encoding="utf-8")}
    )
    assert "~ Changed" in r.text and "contact.full_name" in r.text
    assert ".id" not in r.text and "Update my current profile" in r.text
    assert "Save as a new profile" in r.text


def reimport_de(client: TestClient) -> str:
    text = (FIX / "cv_de.txt").read_text(encoding="utf-8")
    r = client.post("/profile/import", data={"text": text})
    return str(r.url).rsplit("/", 1)[-1]


def test_first_import_does_not_ask_where_to_save(client: TestClient) -> None:
    text = (FIX / "cv_en.txt").read_text(encoding="utf-8")
    r = client.post("/profile/import", data={"text": text})
    assert "Where should this go?" not in r.text


def test_update_choice_overwrites_the_current_profile(client: TestClient, tmp_path: Path) -> None:
    import_en(client)
    pid = reimport_de(client)
    done = client.post(f"/profile/review/{pid}", data={"action": "confirm", "target": "update"})
    assert "Profile saved" in done.text and "Lena Schneider" in done.text
    assert not (tmp_path / "profiles.json").exists()


def test_new_profile_choice_keeps_the_old_one(client: TestClient, tmp_path: Path) -> None:
    import_en(client)
    pid = reimport_de(client)
    done = client.post(
        f"/profile/review/{pid}",
        data={"action": "confirm", "target": "new", "new_name": "German roles"},
    )
    assert "Saved as the new profile" in done.text and "German roles" in done.text
    old = (tmp_path / "profile" / "profile.json").read_text(encoding="utf-8")
    assert "Alex Morgan" in old and "Lena Schneider" not in old
    assert list((tmp_path / "profiles" / "german-roles" / "source").glob("*"))
    assert len(list((tmp_path / "profile" / "source").glob("*"))) == 1  # only the first upload


def test_new_profile_needs_a_name_and_keeps_the_import(client: TestClient) -> None:
    import_en(client)
    pid = reimport_de(client)
    bad = client.post(
        f"/profile/review/{pid}", data={"action": "confirm", "target": "new", "new_name": " "}
    )
    assert bad.status_code == 400 and "Give the profile a name" in bad.text
    ok = client.post(
        f"/profile/review/{pid}",
        data={"action": "confirm", "target": "new", "new_name": "Second"},
    )
    assert ok.status_code == 200 and "Saved as the new profile" in ok.text


def test_cancel_changes_nothing(client: TestClient, tmp_path: Path) -> None:
    text = (FIX / "cv_en.txt").read_text(encoding="utf-8")
    r = client.post("/profile/import", data={"text": text})
    pid = str(r.url).rsplit("/", 1)[-1]
    r = client.post(f"/profile/review/{pid}", data={"action": "cancel"})
    assert "Nothing was changed" in r.text
    assert not (tmp_path / "profile" / "profile.json").exists()


def test_file_upload_and_errors(client: TestClient) -> None:
    r = client.post("/profile/import", files={"file": ("cv.exe", b"x" * 100)})
    assert r.status_code == 400 and "PDF, DOCX, or TXT" in r.text
    r = client.post("/profile/import", data={"text": ""})
    assert r.status_code == 400 and "Choose a CV file" in r.text
    r = client.post(
        "/profile/import",
        files={"file": ("cv.txt", (FIX / "cv_de.txt").read_bytes())},
        data={"text": "Skills: GraphQL, Terraform"},
    )
    assert "Review before saving" in r.text and "Lena" in r.text and "Schneider" in r.text
    assert "GraphQL" in r.text


def test_edit_field_and_validation_error(client: TestClient) -> None:
    import_en(client)
    r = client.get("/profile/edit", params={"path": "contact.email"})
    assert 'value="alex.morgan@example.com"' in r.text
    r = client.post("/profile/edit", data={"path": "contact.email", "value": "new@example.com"})
    assert "Saved contact.email" in r.text and "new@example.com" in r.text
    r = client.post("/profile/edit", data={"path": "personal.birth_date", "value": "not a date"})
    assert r.status_code == 422 and 'aria-invalid="true"' in r.text and 'role="alert"' in r.text


def test_edit_dates(client: TestClient) -> None:
    import_en(client)
    path = "experience[exp-1].end"
    r = client.post("/profile/edit", data={"path": path, "year": "2024", "month": "5"})
    assert "05/2024" in r.text
    r = client.post("/profile/edit", data={"path": path, "year": "", "month": ""})
    assert "present" in r.text
    r = client.post("/profile/edit", data={"path": path, "year": "1800", "month": ""})
    assert r.status_code == 422


def test_add_and_delete_items(client: TestClient) -> None:
    import_en(client)
    r = client.post("/profile/add/skills", data={"name": "Rust", "category": "", "level": ""})
    assert "Rust" in r.text
    r = client.post(
        "/profile/add/experience", data={"company": "", "title": "T", "start.year": "2020"}
    )
    assert r.status_code == 422 and "Company" in r.text
    r = client.post(
        "/profile/add/experience",
        data={
            "company": "NewCo",
            "title": "Lead",
            "start.year": "2024",
            "bullets": "Did a thing\nDid another",
        },
    )
    assert "Lead, NewCo" in r.text and "Did another" in r.text
    r = client.post("/profile/delete", data={"path": "experience[exp-3]"})
    assert "NewCo" not in r.text
    assert client.get("/profile/add/nonsense").status_code == 400


def _field_names(html: str) -> set[str]:
    names = set(re.findall(r'name="([\w.]+)"', html))
    return {n for n in names if not n.startswith("__P__")} - {"path"}


def test_add_form_has_the_same_fields_as_edit(client: TestClient) -> None:
    import_en(client)
    for list_path, edit_path in {
        "experience": "experience[exp-1]",
        "education": "education[edu-1]",
        "skills": "skills[0]",
    }.items():
        add = client.get(f"/profile/add/{list_path}").text
        edit = client.get("/profile/edit-card", params={"path": edit_path}).text
        assert _field_names(add) == _field_names(edit)


def test_add_page_offers_a_blank_entry_template(client: TestClient) -> None:
    import_en(client)
    html = client.get("/profile/add/skills").text
    assert "data-add-entry" in html and 'name="__P__name"' in html


def test_several_entries_are_saved_together(client: TestClient) -> None:
    import_en(client)
    r = client.post(
        "/profile/add/skills",
        data={"name": "Zig", "e1__name": "Nim", "e2__name": "", "e3__name": "Crystal"},
    )
    assert "Added 3 entries" in r.text
    assert all(s in r.text for s in ("Zig", "Nim", "Crystal"))
    r = client.post("/profile/add/interests", data={"__value__": "Chess", "e1____value__": "Go"})
    assert "Chess" in r.text and "Go" in r.text


def test_a_bad_entry_keeps_all_entries_on_the_form(client: TestClient) -> None:
    import_en(client)
    r = client.post(
        "/profile/add/experience",
        data={"company": "A", "title": "T", "start.year": "2020", "e1__company": "B"},
    )
    assert r.status_code == 422 and "Entry 2" in r.text
    assert 'value="A"' in r.text and 'value="B"' in r.text


def test_wipe_requires_typed_confirmation(client: TestClient, tmp_path: Path) -> None:
    import_en(client)
    r = client.post("/profile/wipe", data={"confirm": "no"})
    assert r.status_code == 400 and (tmp_path / "profile" / "profile.json").exists()
    r = client.post("/profile/wipe", data={"confirm": "DELETE"})
    assert "No profile yet" in r.text and not (tmp_path / "profile" / "profile.json").exists()


def test_post_without_token_forbidden(client: TestClient) -> None:
    r = client.post("/profile/wipe", data={"confirm": "DELETE"}, headers={"x-tailrd-token": "bad"})
    assert r.status_code == 403


def test_use_ai_uses_injected_client(tmp_path: Path) -> None:
    llm = FakeLlmClient(lambda _r: '{"full_name": "Alex Morgan", "skills": [{"name": "Python"}]}')
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    with TestClient(create_app(settings, llm=llm), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        text = (FIX / "cv_en.txt").read_text(encoding="utf-8")
        r = c.post("/profile/import", data={"text": text, "use_ai": "1"})
    assert "the AI model" in r.text and len(llm.requests) == 1
    assert "alex.morgan@example.com" not in llm.requests[0].user


def test_about_me_and_review_inline_edits_and_export(client: TestClient) -> None:
    r = client.post(
        "/profile/import",
        data={
            "about_me": "Alex Morgan\nalex.morgan@example.com\nBerlin\nSenior Python Engineer at BrightMart Ltd (2021 - present)\nSkills: Python, FastAPI, SQL"
        },
    )
    assert r.status_code == 200 and "Review before saving" in r.text
    pid = str(r.url).rsplit("/", 1)[-1]
    # Submit without explicit action (simulating default confirm) + inline edits + adding a new role
    r2 = client.post(
        f"/profile/review/{pid}",
        data={
            "contact__full_name": "Alex M. Edited",
            "contact__address.city": "Munich",
            "skills.n0__name": "Docker",
            "experience.n0__company": "AddedCorp",
            "experience.n0__title": "Staff Engineer",
            "experience.n0__start.year": "2024",
            "experience.n0__bullets": "Led architecture",
        },
    )
    assert r2.status_code == 200 and "Profile saved" in r2.text
    assert "Alex M. Edited" in r2.text and "AddedCorp" in r2.text and "Docker" in r2.text
    exported = client.get("/profile/export.json")
    assert exported.status_code == 200
    assert exported.json()["contact"]["full_name"] == "Alex M. Edited"


def test_export_downloads_and_import_goes_through_review(client: TestClient) -> None:
    import_en(client)
    dl = client.get("/profile/export.json", params={"download": 1})
    assert dl.headers["content-disposition"].startswith("attachment")
    assert (
        "Export JSON" in client.get("/profile").text
        and "Import JSON" in client.get("/profile").text
    )
    r = client.post("/profile/import-json", files={"file": ("p.json", dl.content)})
    assert r.status_code == 200 and "Review before saving" in r.text
    assert "Loaded from your JSON file" in r.text
    pid = str(r.url).rsplit("/", 1)[-1]
    r = client.post(f"/profile/review/{pid}", data={"action": "confirm"})
    assert "Profile saved" in r.text


def test_json_review_shows_every_property_and_keeps_metrics(client: TestClient) -> None:
    import json

    import_en(client)
    data = client.get("/profile/export.json").json()
    data["experience"][0]["bullets"] = [{"text": "Cut load time", "metrics": ["1.8 s to 0.4 s"]}]
    data["projects"] = [
        {"id": "proj-1", "name": "Dash", "description": "A board", "technologies": ["Rust"],
         "bullets": [{"text": "Shipped it", "metrics": ["40 users"]}]}
    ]  # fmt: skip
    data["skills"][0].update(category="Backend", years=6)
    r = client.post("/profile/import-json", files={"file": ("p.json", json.dumps(data).encode())})
    assert "Back to profile" in r.text and 'href="/profile"' in r.text
    for shown in ("1.8 s to 0.4 s", "Dash", "Rust", "40 users", "Backend", "Salary expectation"):
        assert shown in r.text, shown
    pid = str(r.url).rsplit("/", 1)[-1]
    r = client.post(f"/profile/review/{pid}", data={"action": "confirm"})
    assert "Profile saved" in r.text
    saved = client.get("/profile/export.json").json()
    assert saved["experience"][0]["bullets"][0]["metrics"] == ["1.8 s to 0.4 s"]
    assert saved["projects"][0]["bullets"][0]["metrics"] == ["40 users"]


def test_import_json_rejects_bad_files(client: TestClient) -> None:
    r = client.post("/profile/import-json", files={"file": ("p.json", b"not json")})
    assert r.status_code == 400 and "not a Tailrd profile" in r.text
    r = client.post("/profile/import-json", files={"file": ("p.json", b'{"experience": 5}')})
    assert r.status_code == 400
    assert client.post("/profile/import-json").status_code == 400


def test_no_sample_buttons_on_main_pages_and_demo_page_works(client: TestClient) -> None:
    for path in ("/", "/jobs/new", "/profile"):
        html = client.get(path).text
        assert "Try with a sample job posting" not in html
        assert "Load sample profile" not in html
        assert "&copy; 2026 Tailrd" in html
    demo_page = client.get("/demo")
    assert demo_page.status_code == 200 and "Demo &amp; How to Use Tailrd" in demo_page.text


def test_experience_include_tag_round_trips_in_profile_ui(client: TestClient) -> None:
    import_en(client)
    # Add an experience tagged "if_relevant"
    r = client.post(
        "/profile/add/experience",
        data={
            "company": "Corner Cafe",
            "title": "Barista",
            "start.year": "2024",
            "include": "if_relevant",
        },
    )
    assert r.status_code == 200
    assert "Only if relevant to the job" in r.text
    exported = client.get("/profile/export.json").json()
    added = next(e for e in exported["experience"] if e["company"] == "Corner Cafe")
    assert added["include"] == "if_relevant"

    # Toggle it back to "always" via edit-card
    edit_page = client.get("/profile/edit-card", params={"path": f"experience[{added['id']}]"})
    assert edit_page.status_code == 200 and 'value="if_relevant" selected' in edit_page.text
    r2 = client.post(
        "/profile/edit-card",
        data={
            "path": f"experience[{added['id']}]",
            "company": "Corner Cafe",
            "title": "Barista",
            "start.year": "2024",
            "include": "always",
        },
    )
    assert r2.status_code == 200
    exported2 = client.get("/profile/export.json").json()
    updated = next(e for e in exported2["experience"] if e["id"] == added["id"])
    assert updated["include"] == "always"
