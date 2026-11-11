import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).parent.parent.parent
DE = (ROOT / "samples/jd_de.txt").read_text(encoding="utf-8")
GOOD = "I built REST interfaces with Python and FastAPI."


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    ProfileStore(settings.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def start(client: TestClient) -> str:
    return str(client.post("/jobs/analyze", data={"text": DE}).url).rsplit("/", 1)[-1]


def handler(req: LlmRequest) -> str:
    keys = re.findall(r'key "([^"]+)"', req.user)
    items = [
        {"key": keys[0], "answer": GOOD, "source_ids": ["exp-1.b1"]},
        {"key": keys[1], "answer": "I know it well.", "source_ids": ["does-not-exist"]},
        {"key": keys[2], "answer": "I led 250 people.", "source_ids": ["exp-1.b1"]},
        {"key": "made-up-key", "answer": GOOD, "source_ids": ["exp-1.b1"]},
    ]
    return json.dumps({"suggestions": items})


def test_no_suggest_button_when_ai_is_off(client: TestClient) -> None:
    sid = start(client)
    page = client.get(f"/jobs/{sid}").text
    assert "3 questions" in page and "Suggest answers with AI" not in page
    assert client.post(f"/jobs/{sid}/suggest").status_code == 400


def test_suggestions_keep_only_answers_backed_by_the_profile(client: TestClient) -> None:
    llm = FakeLlmClient(handler)
    client.app.state.llm = llm  # type: ignore[attr-defined]
    sid = start(client)
    page = client.get(f"/jobs/{sid}").text
    assert "Suggest answers with AI" in page and "AI suggestion" not in page
    done = client.post(f"/jobs/{sid}/suggest")
    assert done.status_code == 200
    assert done.text.count("AI suggestion") == 1 and GOOD in done.text
    assert done.text.count("No suggestion") == 2  # unknown source and invented number
    assert "250" not in done.text and 'data-use-suggestion="a-0"' in done.text
    assert "Suggest again" in done.text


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
    client.post(f"/jobs/{sid}/suggest")
    assert not (tmp_path / "profile" / "answers.json").exists()
