import pytest

from tailrd.skills import similar_hit


@pytest.mark.parametrize(
    ("term", "text", "expected"),
    [
        ("SQL", "Maintained PostgreSQL reports", "postgresql"),
        ("Tableau", "Built Power BI dashboards", "power bi"),
        ("CI/CD", "Maintained Jenkins builds", "jenkins"),
        ("Containerization", "used containerisation daily", "containerisation"),
        ("automation", "automating weekly reports", "automating"),
        ("Kubernetes", "Docker and AWS", None),
        ("Excel", "Python and pandas", None),
        ("stakeholder reporting", "Python only", None),
    ],
)
def test_similar_words_are_found_and_unrelated_ones_are_not(
    term: str, text: str, expected: str | None
) -> None:
    assert similar_hit(term, text) == expected
