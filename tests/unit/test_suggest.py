import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.errors import LlmUnavailableError
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).parent.parent.parent
DE = (ROOT / "samples/jd_de.txt").read_text(encoding="utf-8")
GOOD = "I built REST interfaces with Python and FastAPI."
ALSO = "I built and maintained the shipment tracking API."
YEARS_JD = (
    "Senior Python Developer (m/w/d)\nAcme GmbH, München\n\nYour profile\n"
    "- 15+ years of Python development experience\n- FastAPI\n"
)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    ProfileStore(settings.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def start(client: TestClient, text: str = DE) -> str:
    return str(client.post("/jobs/analyze", data={"text": text}).url).rsplit("/", 1)[-1]


def option(answer: str, *ids: str) -> dict[str, object]:
    return {"answer": answer, "source_ids": list(ids)}


def handler(req: LlmRequest) -> str:
    keys = re.findall(r'key "([^"]+)"', req.user)
    items = [
        {
            "key": keys[0],
            "options": [
                option(GOOD, "exp-1.b1"),
                option(ALSO, "exp-1.b1"),
                option(GOOD, "exp-1.b1"),  # duplicate
                option("I know it well.", "does-not-exist"),
                option("I led 250 people.", "exp-1.b1"),
                option("I used it a lot.", "exp-1.b1"),
                option("I used it twice.", "exp-1.b1"),
            ],
        },
        {"key": keys[1], "options": [option("I know it well.", "does-not-exist")]},
        {"key": "made-up-key", "options": [option(GOOD, "exp-1.b1")]},
    ]
    return json.dumps({"suggestions": items})


def test_questions_are_collapsed_with_a_text_area_for_text(client: TestClient) -> None:
    page = client.get(f"/jobs/{start(client)}").text
    assert page.count('<details class="card question"') == 3 and "<details open" not in page
    assert page.count("<textarea") == 3
    assert 'type="text"' not in page.split('id="answers-form"')[1]


def test_number_questions_get_a_plain_number_field(client: TestClient) -> None:
    page = client.get(f"/jobs/{start(client, YEARS_JD)}").text
    assert 'type="number" step="any"' in page


def test_no_suggest_button_when_ai_is_off(client: TestClient) -> None:
    sid = start(client)
    assert "data-suggest-url" not in client.get(f"/jobs/{sid}").text
    r = client.post(f"/jobs/{sid}/suggest")
    assert r.status_code == 400 and "working AI model" in r.json()["error"]


def test_suggest_returns_at_most_three_backed_options(client: TestClient) -> None:
    client.app.state.llm = FakeLlmClient(handler)  # type: ignore[attr-defined]
    sid = start(client)
    page = client.get(f"/jobs/{sid}").text
    assert f'data-suggest-url="/jobs/{sid}/suggest"' in page and " data-option>" not in page
    r = client.post(f"/jobs/{sid}/suggest")
    data = r.json()
    assert r.status_code == 200 and data["asked"] == 3
    # duplicates, unknown sources and invented numbers are dropped; three options at most
    assert list(data["suggestions"].values()) == [[GOOD, ALSO, "I used it a lot."]]


def test_options_are_shown_per_question_and_answers_stay_free_text(client: TestClient) -> None:
    client.app.state.llm = FakeLlmClient(handler)  # type: ignore[attr-defined]
    sid = start(client)
    client.get(f"/jobs/{sid}")
    client.post(f"/jobs/{sid}/suggest")
    page = client.get(f"/jobs/{sid}").text
    assert page.count(" data-option>") == 3 and f'value="{GOOD}"' in page
    assert page.count("checked") == 0  # nothing is picked for the user
    assert page.count("<textarea") == 3
    assert page.count("No options:") == 3  # the hint exists on every question, hidden when unused


def test_ai_errors_come_back_as_a_message(client: TestClient) -> None:
    def down(_req: LlmRequest) -> str:
        raise LlmUnavailableError("The AI model is not reachable.")

    client.app.state.llm = FakeLlmClient(down)  # type: ignore[attr-defined]
    sid = start(client)
    r = client.post(f"/jobs/{sid}/suggest")
    assert r.status_code == 400 and r.json()["error"] == "The AI model is not reachable."
    assert client.post("/jobs/unknown1/suggest").status_code == 404


def test_request_holds_the_questions_and_facts_but_no_personal_data(client: TestClient) -> None:
    llm = FakeLlmClient(handler)
    client.app.state.llm = llm  # type: ignore[attr-defined]
    sid = start(client)
    client.get(f"/jobs/{sid}")
    client.post(f"/jobs/{sid}/suggest")
    text = llm.requests[0].system + llm.requests[0].user
    assert "[exp-1.b1]" in text and "EU Blue Card" in text
    for secret in ("Lena Schneider", "lena.schneider@example.de", "2345678", "Lindenstraße"):
        assert secret not in text


def test_suggestion_does_not_answer_anything_by_itself(client: TestClient, tmp_path: Path) -> None:
    client.app.state.llm = FakeLlmClient(handler)  # type: ignore[attr-defined]
    sid = start(client)
    client.get(f"/jobs/{sid}")
    client.post(f"/jobs/{sid}/suggest")
    assert not (tmp_path / "profile" / "answers.json").exists()
