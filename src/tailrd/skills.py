"""Small vocabulary of skills and synonyms, shared by JD extraction, gap detection and scoring."""

from __future__ import annotations

import re
from functools import lru_cache

# canonical name -> aliases (all matched case-insensitively as whole words)
SYNONYMS: dict[str, tuple[str, ...]] = {
    "Python": ("python", "python3"),
    "SQL": ("sql", "t-sql", "tsql", "plsql", "pl/sql"),
    "pandas": ("pandas",),
    "NumPy": ("numpy",),
    "scikit-learn": ("scikit-learn", "sklearn", "scikit learn"),
    "Power BI": ("power bi", "powerbi", "power-bi"),
    "Tableau": ("tableau",),
    "Excel": ("excel", "ms excel", "microsoft excel"),
    "dbt": ("dbt",),
    "Spark": ("spark", "pyspark", "apache spark"),
    "Airflow": ("airflow", "apache airflow"),
    "Git": ("git", "github", "gitlab"),
    "Docker": ("docker", "containerisation", "containerization"),
    "Kubernetes": ("kubernetes", "k8s"),
    "AWS": ("aws", "amazon web services"),
    "Azure": ("azure", "microsoft azure"),
    "GCP": ("gcp", "google cloud", "google cloud platform"),
    "Terraform": ("terraform",),
    "Linux": ("linux", "unix"),
    "CI/CD": ("ci/cd", "cicd", "continuous integration", "continuous delivery", "gitlab ci"),
    "REST API": ("restful", "rest apis", "rest-schnittstellen", "rest-apis", "rest-schnittstelle"),
    "FastAPI": ("fastapi",),
    "Django": ("django",),
    "Flask": ("flask",),
    "PostgreSQL": ("postgresql", "postgres"),
    "MySQL": ("mysql", "mariadb"),
    "MongoDB": ("mongodb",),
    "Redis": ("redis",),
    "Java": ("java",),
    "JavaScript": ("javascript",),
    "TypeScript": ("typescript",),
    "React": ("react", "react.js", "reactjs"),
    "Node.js": ("node.js", "nodejs"),
    "C#": ("c#",),
    ".NET": (".net", "dotnet"),
    "C++": ("c++",),
    "Golang": ("golang",),
    "Rust": ("rust",),
    "pytest": ("pytest", "automatisierte tests", "automated tests", "unit tests", "unit-tests"),
    "Scrum": ("scrum",),
    "Agile": ("agile", "agil", "kanban"),
    "Jira": ("jira",),
    "SAP": ("sap",),
    "Machine Learning": ("machine learning", "maschinelles lernen"),
    "Data Warehouse": ("data warehouse", "datawarehouse", "dwh"),
    "ETL": ("etl", "elt"),
    "Forecasting": ("forecasting", "forecast", "prognose", "prognosen"),
    "Dashboards": ("dashboard", "dashboards"),
    "A/B Testing": ("a/b testing", "a/b tests", "ab testing"),
}  # fmt: skip


@lru_cache
def _patterns() -> dict[str, re.Pattern[str]]:
    out: dict[str, re.Pattern[str]] = {}
    for canonical, aliases in SYNONYMS.items():
        alt = "|".join(
            re.escape(a) for a in sorted({canonical.lower(), *aliases}, key=len, reverse=True)
        )
        out[canonical] = re.compile(
            rf"(?<![\w+#.]){'(?:' + alt + ')'}(?![\w+#]|\.\w)", re.IGNORECASE
        )
    return out


def find_skills(text: str) -> list[str]:
    """Canonical skills mentioned in text, in order of first appearance."""
    hits = []
    for canonical, pattern in _patterns().items():
        match = pattern.search(text)
        if match:
            hits.append((match.start(), canonical))
    return [name for _, name in sorted(hits)]


def canonical_skill(term: str) -> str | None:
    """Canonical name when the whole term is a known skill or alias."""
    cleaned = term.strip()
    for canonical, pattern in _patterns().items():
        if pattern.fullmatch(cleaned):
            return canonical
    return None


def mentions(text: str, skill: str) -> bool:
    """Does text mention this skill (or any synonym)? Unknown skills match as plain words."""
    canonical = canonical_skill(skill)
    if canonical:
        return bool(_patterns()[canonical].search(text))
    return bool(re.search(rf"(?<![\w]){re.escape(skill.strip())}(?![\w])", text, re.IGNORECASE))
