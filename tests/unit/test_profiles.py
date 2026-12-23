import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd import ai_status as ai_module
from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.essays.service import folder_from_ref, list_sheets, target_for_job
from tailrd.essays.store import AnswerSheet, SavedAnswer
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.models.application import Application
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Contact, Profile
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.tracker.db import connect
from tailrd.tracker.repo import TrackerRepo


def make_profile(name: str) -> Profile:
    return Profile(contact=Contact(full_name=name))


def test_a_fresh_install_has_one_profile_in_the_original_folder(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    assert [p.name for p in reg.list()] == ["My profile"] and reg.active_id == "default"
    assert reg.active_dir() == tmp_path / "profile"  # existing installs need no migration


def test_create_switch_rename_and_separate_folders(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    second = reg.create("Data roles")
    assert second.id == "data-roles" and reg.active_id == "default"  # creating does not switch
    reg.switch(second.id)
    assert reg.active_dir() == tmp_path / "profiles" / "data-roles"
    ProfileStore(reg.active_dir()).save(make_profile("Data Person"))
    ProfileStore(reg.dir_of("default")).save(make_profile("Main Person"))
    assert ProfileStore(reg.dir_of("data-roles")).load().contact.full_name == "Data Person"  # type: ignore[union-attr]
    assert ProfileStore(tmp_path / "profile").load().contact.full_name == "Main Person"  # type: ignore[union-attr]
    reg.rename("data-roles", "Analytics")
    assert reg.get("data-roles").name == "Analytics"
    assert ProfileRegistry(tmp_path).active_id == "data-roles"  # persisted


def test_copy_duplicates_the_data(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    ProfileStore(reg.dir_of("default")).save(make_profile("Main Person"))
    roles = "suggested_roles.json"
    (reg.dir_of("default") / roles).write_text("{}", encoding="utf-8")
    copy = reg.create("Copy of main", copy_from="default")
    assert not (reg.dir_of(copy.id) / roles).exists() and (reg.dir_of("default") / roles).exists()
    assert ProfileStore(reg.dir_of(copy.id)).load().contact.full_name == "Main Person"  # type: ignore[union-attr]


def test_complete_switch_drops_copied_role_suggestions(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    copy = reg.create("Copy")
    main_roles, copy_roles = (reg.dir_of(i) / "suggested_roles.json" for i in ("default", copy.id))
    for path in (main_roles, copy_roles):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old", encoding="utf-8")
    reg.switch("default", separate=True)
    assert main_roles.is_file()  # the original is never touched
    reg.switch(copy.id, separate=False)
    assert copy_roles.is_file()
    reg.switch(copy.id, separate=True)
    assert not copy_roles.exists() and main_roles.is_file()
    copy_roles.write_text("own", encoding="utf-8")
    reg.switch(copy.id, separate=True)
    assert copy_roles.is_file()


def test_validation(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    for bad in ("", "   ", "x" * 61):
        with pytest.raises(ProfileValidationError):
            reg.create(bad)
    reg.create("Second")
    with pytest.raises(ProfileValidationError, match="already exists"):
        reg.create("second")
    with pytest.raises(ProfileValidationError, match="does not exist"):
        reg.switch("nope")
    with pytest.raises(ProfileValidationError):
        reg.rename("nope", "Whatever")
    for i in range(10):
        reg.create(f"P{i}")
    with pytest.raises(ProfileValidationError, match="at most"):
        reg.create("one too many")


def test_delete_removes_files_and_keeps_at_least_one(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    with pytest.raises(ProfileValidationError, match="at least one"):
        reg.delete("default")
    other = reg.create("Other")
    ProfileStore(reg.dir_of(other.id)).save(make_profile("Other Person"))
    reg.switch(other.id)
    reg.delete(other.id)
    assert reg.active_id == "default" and not (tmp_path / "profiles" / other.id).exists()


def test_deleting_the_first_profile_hands_its_folder_to_the_next(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    ProfileStore(reg.dir_of("default")).save(make_profile("Main Person"))
    other = reg.create("Other")
    ProfileStore(reg.dir_of(other.id)).save(make_profile("Other Person"))
    reg.delete("default")
    assert [p.id for p in reg.list()] == [other.id] and reg.active_id == other.id
    assert ProfileStore(reg.active_dir()).load().contact.full_name == "Other Person"  # type: ignore[union-attr]
    assert reg.active_dir() == tmp_path / "profile"


def test_a_damaged_index_falls_back_to_the_default(tmp_path: Path) -> None:
    (tmp_path / "profiles.json").write_text("{not json", encoding="utf-8")
    assert ProfileRegistry(tmp_path).active_id == "default"
    (tmp_path / "profiles.json").write_text(
        json.dumps({"active": "ghost", "profiles": []}), encoding="utf-8"
    )
    assert ProfileRegistry(tmp_path).active_id == "default"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(ai_module, "is_ollama_reachable", lambda _u: False)
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path / "data")
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_single_profile_by_default_then_add_switch_rename_delete(client: TestClient) -> None:
    page = client.get("/profile").text
    assert "Manage profiles" in page and "My profile" in page
    assert (
        'id="header-profile-select"' not in page.split("</header>")[0]
    )  # no header switcher with one profile

    added = client.post("/profiles/new", data={"name": "Data roles"})
    assert "Created" in added.text and added.url.path == "/profiles/switch"  # it asks first
    client.post("/profiles/switch", data={"id": "data-roles", "mode": "profile_only"})
    page = client.get("/profile").text
    header = page.split("</header>")[0]
    assert 'id="header-profile-select"' in header and 'value="data-roles" selected' in header
    assert ">Data roles</option>" in header

    switched = client.post("/profiles/switch", data={"id": "default", "mode": "profile_only"})
    assert "Now using the profile" in switched.text and 'value="default" selected' in switched.text

    renamed = client.post("/profiles/rename", data={"id": "default", "name": "Main CV"})
    assert "Renamed to" in renamed.text and "Main CV" in renamed.text

    client.post("/profiles/switch", data={"id": "data-roles", "mode": "complete"})
    gone = client.post("/profiles/delete", data={"id": "data-roles"})
    assert "Deleted the profile" in gone.text and 'id="header-profile-select"' not in gone.text

    last = client.post("/profiles/delete", data={"id": "default"})
    assert last.status_code == 400 and "at least one" in last.text


def test_each_profile_keeps_its_own_data(client: TestClient, tmp_path: Path) -> None:
    client.post("/profile/assets/photo", files={"file": ("a.jpg", _jpeg(), "image/jpeg")})
    assert client.get("/profile/assets/photo").status_code == 200
    client.post("/profiles/new", data={"name": "Second"})
    client.post("/profiles/switch", data={"id": "second", "mode": "profile_only"})
    assert client.get("/profile/assets/photo").status_code == 404  # a new profile starts empty
    client.post("/profile/assets/photo", files={"file": ("b.jpg", _jpeg(), "image/jpeg")})
    assert (tmp_path / "data" / "profiles" / "second" / "assets").is_dir()
    client.post("/profiles/switch", data={"id": "default", "mode": "profile_only"})
    assert client.get("/profile/assets/photo").status_code == 200


def test_bad_input_is_explained(client: TestClient) -> None:
    assert client.post("/profiles/new", data={"name": ""}).status_code == 400
    assert client.post("/profiles/switch", data={"id": "nope"}).status_code == 400
    assert client.post("/profiles/rename", data={"id": "default", "name": " "}).status_code == 400


def test_header_picker_asks_in_place_and_files_are_kept_by_the_browser(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/profiles/new", data={"name": "Second"})
    page = client.get("/tracker").text
    header = page.split("</header>")[0]
    assert "<dialog" in header and header.count('name="mode"') == 2  # no page in between

    script = re.search(r'src="(/static/app\.js\?v=\w+)"', page)
    assert script and "immutable" in client.get(script[1]).headers["cache-control"]
    assert client.get("/static/app.js").headers["cache-control"] == "no-cache"
    assert client.get("/tracker").headers["cache-control"] == "no-store"  # personal data

    asked: list[str] = []
    monkeypatch.setattr(ai_module, "is_ollama_reachable", lambda url: bool(asked.append(url)))
    client.app.state.settings = client.app.state.settings.model_copy(  # type: ignore[attr-defined]
        update={"llm_provider": "ollama"}
    )
    for _ in range(3):
        client.get("/")
    assert len(asked) == 1  # a stopped Ollama no longer slows down every page


def test_switching_asks_first_and_then_goes_on(client: TestClient, tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path / "data")
    reg.create("Second")
    asked = client.post("/profiles/switch", data={"id": "second", "back": "/tracker"})
    assert asked.url.path == "/profiles/switch" and 'value="/tracker"' in asked.text
    assert reg.active_id == "default"  # nothing happens before the answer

    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    repo.add(application("Main Company"))
    form = {"id": "second", "back": "/tracker", "mode": "complete"}
    done = client.post("/profiles/switch", data=form)
    assert done.url.path == "/tracker" and "Main Company" not in done.text
    form["mode"] = "profile_only"
    assert "Main Company" in client.post("/profiles/switch", data=form).text

    form = {"id": "default", "back": "/jobs/abc/options", "mode": "complete"}
    assert client.post("/profiles/switch", data=form).url.path == "/"  # that job was Second's
    form["back"] = "//evil.example"
    assert client.post("/profiles/switch", data=form).url.path == "/profile"


def application(company: str) -> Application:
    return Application(company=company, role="Analyst", job_id="J1", jd_hash="same-text")


def draft(draft_id: str) -> DraftRecord:
    jd = JobDescription(company="Acme", role_title="Analyst", job_id="J1", raw_text="text")
    return DraftRecord(id=draft_id, source="rules", result_jd=jd)


def test_a_complete_switch_separates_jobs_and_loses_nothing(tmp_path: Path) -> None:
    reg = ProfileRegistry(tmp_path)
    reg.create("Second")
    repo, drafts = TrackerRepo(tmp_path / "tailrd.db"), DraftStore(tmp_path / "drafts")
    old = repo.add(application("Acme"))
    with connect(repo.db_path) as conn:
        conn.execute("UPDATE applications SET profile = ''")  # from before owners were noted
    drafts.save(draft("draft-main"))
    assert reg.search_prefs_path() == tmp_path / "job_search.json"

    reg.switch("second", separate=True)
    assert repo.list_all() == [] and repo.find_by_hash("same-text") == []
    assert repo.find_existing("Acme", "Analyst", "J1", "same-text", job_id_is_real=True) is None
    assert drafts.list_all() == []
    assert reg.search_prefs_path() == tmp_path / "profiles" / "second" / "job_search.json"
    assert reg.output_sub() == Path("_Profiles/second")
    mine = repo.add(application("Acme"))
    drafts.save(draft("draft-second"))

    reg.switch("default")  # keeps the choice
    assert reg.separate and [a.id for a in repo.list_all()] == [old.id]
    assert [d.id for d in drafts.list_all()] == ["draft-main"] and reg.output_sub() == Path()

    reg.switch("second", separate=False)
    assert {a.id for a in repo.list_all()} == {old.id, mine.id}
    assert len(drafts.list_all()) == 2 and reg.output_sub() == Path()

    reg.switch("default", separate=True)
    reg.delete("second")
    assert {a.id for a in repo.list_all()} == {old.id, mine.id}  # not lost with the profile


def test_answer_folders_follow_the_switch(tmp_path: Path) -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp_path / "data"),
        TAILRD_OUTPUT_DIR=str(tmp_path / "out"),
    )
    reg = ProfileRegistry(settings.data_dir)
    reg.create("Second")

    def answer_a_question() -> Path:
        target = target_for_job(settings, "Acme", "Analyst")
        sheet = AnswerSheet(
            company="Acme",
            role="Analyst",
            answers=[SavedAnswer(id="a1", question="Why?", text="Data.")],
        )
        target.store.save(sheet)
        assert folder_from_ref(settings, target.ref).resolve() == target.folder.resolve()
        return target.folder.resolve()

    first = answer_a_question()
    reg.switch("second", separate=True)
    assert list_sheets(settings) == []
    second = answer_a_question()
    assert second != first and [e.folder for e in list_sheets(settings)] == [second]
    reg.switch("default")
    assert [e.folder for e in list_sheets(settings)] == [first]
    reg.switch("default", separate=False)
    assert {e.folder for e in list_sheets(settings)} == {first, second}


def _jpeg() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (600, 800), (120, 130, 140)).save(buffer, "JPEG")
    return buffer.getvalue()
