import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tailrd import ai_status as ai_module
from tailrd.api.main import create_app
from tailrd.config import Settings

LAYOUTS = [
    "academic_compact", "ats_safe", "dark_sidebar", "executive_banner", "international_en",
    "lebenslauf_de", "minimal_centered", "modern_two_column",
]  # fmt: skip


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(ai_module, "is_ollama_reachable", lambda _u: False)
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path / "data")
    )
    app = create_app(settings)
    app.state.env_path = tmp_path / ".env"
    with TestClient(app, follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = app.state.token
        yield c


def image(fmt: str, size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (120, 130, 140)).save(buffer, fmt)
    return buffer.getvalue()


def test_settings_is_in_the_header_and_the_tour_in_the_footer(client: TestClient) -> None:
    page = client.get("/").text
    footer = page.split("<footer")[1]
    assert "data-tour-start" in footer and 'href="/demo"' not in footer and "Settings" not in footer
    header = page.split("</header>")[0]
    assert (
        "data-theme-select" not in header
        and 'href="/settings"' in header.split('class="header-right"')[0]
    )
    assert 'href="/demo"' not in header


def test_theme_lives_on_the_settings_page(client: TestClient) -> None:
    page = client.get("/settings").text
    assert page.count("data-theme-select") == 1 and "Appearance" in page


def test_settings_offers_layouts_as_pictures(client: TestClient) -> None:
    page = client.get("/settings").text
    assert page.count('name="default_layout"') == len(LAYOUTS)
    assert "data-clear-radios" in page and "Automatic card" not in page
    for layout in LAYOUTS:
        assert f"/layouts/{layout}/preview.png" in page
    assert "Sample of the ATS-Safe layout" in page and "Enlarge sample" in page


@pytest.mark.parametrize("with_profile", [False, True])
def test_profile_page_lets_you_upload_photo_and_signature(
    client: TestClient, with_profile: bool
) -> None:
    if with_profile:
        client.post(
            "/profile/import",
            data={
                "about_me": "Sam Doe, sam@example.com. Python developer at Acme Ltd, London from 2020 to 2024."
            },
        )
        client.post("/profile/review/x", data={"action": "cancel"})
    page = client.get("/profile").text
    assert 'id="quick-photo"' in page and 'id="quick-signature"' in page
    assert page.count("image/jpeg") >= 2 and page.count("image/png") >= 2
    assert 'action="/profile/assets/photo"' in page and 'action="/profile/assets/signature"' in page


def test_uploading_jpeg_photo_and_png_or_jpeg_signature_works(client: TestClient) -> None:
    photo = client.post(
        "/profile/assets/photo", files={"file": ("me.jpg", image("JPEG", (600, 800)), "image/jpeg")}
    )
    assert photo.status_code == 200 and "Photo saved" in photo.text
    for name, fmt, mime in (("sig.png", "PNG", "image/png"), ("sig.jpg", "JPEG", "image/jpeg")):
        done = client.post(
            "/profile/assets/signature", files={"file": (name, image(fmt, (450, 150)), mime)}
        )
        assert done.status_code == 200 and "Signature saved" in done.text
    page = client.get("/profile/assets").text
    assert "Delete photo" in page and "Delete signature" in page
    assert client.get("/profile/assets/photo").status_code == 200


def test_layout_preview_images(client: TestClient, tmp_path: Path) -> None:
    r = client.get("/layouts/ats_safe/preview.png", params={"lang": "de"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG")
    width, height = Image.open(io.BytesIO(r.content)).size
    assert width > 400 and height > width  # portrait page
    cached = list((tmp_path / "data" / "cache" / "layout-previews").glob("cv-ats_safe-de-*.png"))
    assert len(cached) == 1
    again = client.get("/layouts/ats_safe/preview.png", params={"lang": "de"})
    assert again.content == r.content
    assert client.get("/layouts/nope/preview.png").status_code == 404
    assert client.get("/layouts/ats_safe/preview.png", params={"lang": "fr"}).status_code == 404
    assert client.get("/layouts/..%2F..%2Fetc/preview.png").status_code == 404


def test_letter_layout_previews(client: TestClient) -> None:
    for layout in ("din5008_de", "modern_letter", "minimal_letter", "standard_en"):
        r = client.get(f"/layouts/letter/{layout}/preview.png", params={"lang": "de"})
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG"), layout
    assert client.get("/layouts/letter/ats_safe/preview.png").status_code == 404  # a CV layout
    assert client.get("/layouts/modern_letter/preview.png").status_code == 404  # a letter layout


def test_settings_has_a_collapsed_letter_picker(client: TestClient) -> None:
    page = client.get("/settings").text
    assert page.count('name="default_letter_layout"') == 4
    assert (
        page.count('<details class="layout-details"') == 2
        and '<details class="layout-details" open' not in page
    )
    assert "DE only" in page and "EN only" in page
    saved = client.post(
        "/settings", data={"provider": "ollama", "default_letter_layout": "modern_letter"}
    )
    assert saved.status_code == 200
    assert 'value="modern_letter" checked' in client.get("/settings").text
