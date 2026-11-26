import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd import ai_status as ai_module
from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.models.profile import Contact, Profile
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore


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
    copy = reg.create("Copy of main", copy_from="default")
    assert ProfileStore(reg.dir_of(copy.id)).load().contact.full_name == "Main Person"  # type: ignore[union-attr]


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
    assert "Created" in added.text and "switched" in added.text
    page = client.get("/profile").text
    header = page.split("</header>")[0]
    assert 'id="header-profile-select"' in header and 'value="data-roles" selected' in header
    assert ">Data roles</option>" in header

    switched = client.post("/profiles/switch", data={"id": "default"})
    assert "Now using the profile" in switched.text and 'value="default" selected' in switched.text

    renamed = client.post("/profiles/rename", data={"id": "default", "name": "Main CV"})
    assert "Renamed to" in renamed.text and "Main CV" in renamed.text

    client.post("/profiles/switch", data={"id": "data-roles"})
    gone = client.post("/profiles/delete", data={"id": "data-roles"})
    assert "Deleted the profile" in gone.text and 'id="header-profile-select"' not in gone.text

    last = client.post("/profiles/delete", data={"id": "default"})
    assert last.status_code == 400 and "at least one" in last.text


def test_each_profile_keeps_its_own_data(client: TestClient, tmp_path: Path) -> None:
    client.post("/profile/assets/photo", files={"file": ("a.jpg", _jpeg(), "image/jpeg")})
    assert client.get("/profile/assets/photo").status_code == 200
    client.post("/profiles/new", data={"name": "Second"})
    assert client.get("/profile/assets/photo").status_code == 404  # a new profile starts empty
    client.post("/profile/assets/photo", files={"file": ("b.jpg", _jpeg(), "image/jpeg")})
    assert (tmp_path / "data" / "profiles" / "second" / "assets").is_dir()
    client.post("/profiles/switch", data={"id": "default"})
    assert client.get("/profile/assets/photo").status_code == 200


def test_bad_input_is_explained(client: TestClient) -> None:
    assert client.post("/profiles/new", data={"name": ""}).status_code == 400
    assert client.post("/profiles/switch", data={"id": "nope"}).status_code == 400
    assert client.post("/profiles/rename", data={"id": "default", "name": " "}).status_code == 400


def _jpeg() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (600, 800), (120, 130, 140)).save(buffer, "JPEG")
    return buffer.getvalue()
