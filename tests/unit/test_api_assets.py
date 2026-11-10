import base64
import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).parent.parent.parent


def photo_bytes(size=(800, 1000)) -> bytes:  # type: ignore[no-untyped-def]
    buf = io.BytesIO()
    Image.new("RGB", size, (100, 120, 140)).save(buf, "JPEG")
    return buf.getvalue()


def signature_png() -> bytes:
    img = Image.new("RGBA", (600, 200), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(50, 120), (250, 60), (500, 150)], fill=(0, 0, 90, 255), width=6)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    ProfileStore(settings.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_page_explains_privacy_and_photo_note(client: TestClient) -> None:
    r = client.get("/profile/assets")
    assert "never sent to an AI model" in r.text and "In Germany a photo is optional" in r.text
    assert "No photo stored." in r.text and "No signature stored." in r.text
    assert client.get("/profile/assets/photo").status_code == 404


def test_upload_photo_with_crop(client: TestClient, tmp_path: Path) -> None:
    r = client.post(
        "/profile/assets/photo",
        files={"file": ("me.jpg", photo_bytes())},
        data={"cx": "0.1", "cy": "0.0", "cw": "0.8", "ch": "0.9"},
    )
    assert "Photo saved" in r.text and 'alt="Your stored photo"' in r.text
    stored = tmp_path / "profile" / "assets" / "photo.jpg"
    img = Image.open(stored)
    assert abs(img.width / img.height - 0.75) < 0.01 and img.width <= 450
    profile = ProfileStore(tmp_path / "profile").load()
    assert profile is not None and profile.personal.photo_file == "photo.jpg"
    served = client.get("/profile/assets/photo")
    assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg"
    assert served.headers["cache-control"] == "no-store"


def test_bad_uploads_give_plain_errors(client: TestClient) -> None:
    r = client.post("/profile/assets/photo", files={"file": ("x.jpg", b"not an image")})
    assert r.status_code == 400 and "JPEG, PNG or WebP" in r.text
    r = client.post("/profile/assets/photo", files={"file": ("x.jpg", photo_bytes((100, 100)))})
    assert r.status_code == 400 and "too small" in r.text
    r = client.post(
        "/profile/assets/photo",
        files={"file": ("x.jpg", photo_bytes())},
        data={"cx": "x", "cy": "0", "cw": "1", "ch": "1"},
    )
    assert r.status_code == 400 and "crop area is not valid" in r.text
    r = client.post("/profile/assets/signature", data={})
    assert r.status_code == 400 and "Draw your signature" in r.text


def test_signature_upload_and_drawn(client: TestClient, tmp_path: Path) -> None:
    r = client.post("/profile/assets/signature", files={"file": ("s.png", signature_png())})
    assert "Signature saved" in r.text
    path = tmp_path / "profile" / "assets" / "signature.png"
    assert Image.open(path).mode == "RGBA"
    url = "data:image/png;base64," + base64.b64encode(signature_png()).decode()
    path.unlink()
    r = client.post("/profile/assets/signature", data={"drawn": url})
    assert "Signature saved" in r.text and path.is_file()
    assert (
        client.post(
            "/profile/assets/signature", data={"drawn": "data:text/html;base64,AAAA"}
        ).status_code
        == 400
    )


def test_delete_removes_file_and_profile_reference(client: TestClient, tmp_path: Path) -> None:
    client.post("/profile/assets/photo", files={"file": ("me.jpg", photo_bytes())})
    r = client.post("/profile/assets/photo/delete")
    assert "was deleted" in r.text and not (tmp_path / "profile" / "assets" / "photo.jpg").exists()
    profile = ProfileStore(tmp_path / "profile").load()
    assert profile is not None and profile.personal.photo_file is None
    assert client.post("/profile/assets/other/delete").url.path == "/profile/assets"


def test_changes_need_the_session_token(client: TestClient) -> None:
    r = client.post(
        "/profile/assets/photo",
        files={"file": ("me.jpg", photo_bytes())},
        headers={"x-tailrd-token": "bad"},
    )
    assert r.status_code == 403
