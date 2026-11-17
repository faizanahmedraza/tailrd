"""Unit tests for notification endpoints and UI markup."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.models.application import Application
from tailrd.tracker.repo import TrackerRepo


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp_path / "data"),
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        yield c


def test_tracker_due_json_returns_only_open_due_items(client: TestClient, tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    today = date.today()
    due_app = repo.add(
        Application(
            company="Acme",
            role="Backend Engineer",
            job_id="A1",
            jd_hash="h1",
            status="applied",
            follow_up_on=today - timedelta(days=1),
        )
    )
    repo.add(
        Application(
            company="FutureCo",
            role="Dev",
            job_id="F1",
            jd_hash="h2",
            status="applied",
            follow_up_on=today + timedelta(days=3),
        )
    )
    repo.add(
        Application(
            company="ClosedCo",
            role="Dev",
            job_id="C1",
            jd_hash="h3",
            status="rejected",
            follow_up_on=today - timedelta(days=2),
        )
    )

    resp = client.get("/tracker/due.json")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    payload = resp.json()
    assert payload["today"] == today.isoformat()
    assert payload["due"] == [
        {
            "id": due_app.id,
            "company": "Acme",
            "role": "Backend Engineer",
            "follow_up_on": (today - timedelta(days=1)).isoformat(),
        }
    ]


def test_pages_load_notify_script_and_settings_card(client: TestClient) -> None:
    home = client.get("/")
    assert home.status_code == 200
    assert "/static/notify.js" in home.text

    settings_page = client.get("/settings")
    assert settings_page.status_code == 200
    assert "data-notify-settings" in settings_page.text
    assert "data-notify-toggle" in settings_page.text
    assert "data-notify-test" in settings_page.text
