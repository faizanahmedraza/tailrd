import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings


@pytest.fixture
def client() -> TestClient:
    app = create_app(Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake"))  # type: ignore[call-arg]
    return TestClient(app)


def test_health(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"


def test_home_renders_with_token(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert client.app.state.token in r.text  # type: ignore[attr-defined]
    assert "runs on this computer" in r.text


def test_mutating_request_without_token_is_forbidden(client: TestClient) -> None:
    assert client.post("/anything").status_code == 403


def test_mutating_request_with_token_passes_guard(client: TestClient) -> None:
    r = client.post("/anything", headers={"x-tailrd-token": client.app.state.token})  # type: ignore[attr-defined]
    assert r.status_code == 404  # guard passed; route does not exist


def test_cross_origin_write_blocked(client: TestClient) -> None:
    r = client.post(
        "/anything",
        headers={"x-tailrd-token": client.app.state.token, "origin": "https://evil.example"},  # type: ignore[attr-defined]
    )
    assert r.status_code == 403


def test_foreign_host_blocked(client: TestClient) -> None:
    assert client.get("/health", headers={"host": "evil.example"}).status_code == 403
