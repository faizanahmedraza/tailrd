"""Where the job text comes from: pasted text, the link field, or a link in the text box."""

import pytest

from tailrd.errors import JdIncompleteError
from tailrd.jd import intake
from tailrd.jd.fetcher import FetchedPage


@pytest.fixture
def fetched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []

    def fake(url: str, *, proxy: str = "") -> FetchedPage:
        asked.append(url)
        return FetchedPage(text="Job text", final_url=url)

    monkeypatch.setattr(intake, "fetch_page", fake)
    return asked


def test_a_lone_link_in_the_text_box_is_fetched(fetched: list[str]) -> None:
    link = "https://example.com/careers/job-123"
    assert intake.get_job_text(f"  {link}\n", "") == ("Job text", link)
    assert fetched == [link]


def test_text_that_only_contains_a_link_stays_text(fetched: list[str]) -> None:
    text = "Data Analyst at Northwind\nApply at https://example.com/careers/job-123"
    assert intake.get_job_text(text, "") == (text, None)
    assert intake.get_job_text(text, "https://example.com/a") == (text, "https://example.com/a")
    assert fetched == []


def test_nothing_given_asks_for_the_job(fetched: list[str]) -> None:
    with pytest.raises(JdIncompleteError):
        intake.get_job_text("  ", None)
    assert fetched == []
