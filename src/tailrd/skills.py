"""Small vocabulary of skills and synonyms, shared by JD extraction, gap detection and scoring."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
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


# Words that mean about the same for a recruiter. Every phrase is lower case.
RELATED_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"sql", "postgresql", "postgres", "mysql", "t-sql", "sql server", "sqlite", "oracle", "relational database", "relational databases", "datenbank", "datenbanken", "datenbankdesign", "datenbankentwicklung", "database design"}),
    frozenset({"power bi", "tableau", "looker", "qlik", "business intelligence", "bi tools", "bi tool", "data visualization", "data visualisation", "datenvisualisierung", "reporting", "berichtswesen"}),
    frozenset({"rest api", "rest", "restful", "api", "apis", "web service", "web services", "schnittstelle", "schnittstellen", "rest-schnittstellen", "rest-schnittstelle", "api-entwicklung", "api development"}),
    frozenset({"ci/cd", "continuous integration", "continuous delivery", "gitlab ci", "github actions", "jenkins", "pipelines", "build pipeline", "deployment-pipelines"}),
    frozenset({"pytest", "testing", "unit tests", "unit test", "automated tests", "test automation", "tests", "testautomatisierung", "automatisierte tests", "quality assurance", "qa", "qualitätssicherung", "software testing", "softwaretests"}),
    frozenset({"agile", "scrum", "kanban", "sprint", "sprints", "agil", "agile methoden", "agile entwicklung", "agile development"}),
    frozenset({"aws", "azure", "gcp", "google cloud", "cloud", "cloud computing", "cloud infrastructure", "cloud-infrastruktur"}),
    frozenset({"machine learning", "scikit-learn", "sklearn", "predictive modelling", "predictive modeling", "forecasting", "prognose", "maschinelles lernen"}),
    frozenset({"artificial intelligence", "ai", "ki", "ai/ml", "ki/ml", "künstliche intelligenz", "agentic ai", "autonomous agent", "agentic systems", "agentensysteme", "ai agents", "ki-agenten", "generative ai", "genai", "llm", "llms"}),
    frozenset({"etl", "elt", "data pipeline", "data pipelines", "datenpipelines", "airflow", "dbt", "data integration", "datenintegration", "data engineering", "datentechnik", "data processing", "datenverarbeitung"}),
    frozenset({"data modeling", "data modelling", "datenmodellierung"}),
    frozenset({"git", "github", "gitlab", "version control", "versionskontrolle", "versionsverwaltung"}),
    frozenset({"data analysis", "analytics", "pandas", "numpy", "datenanalyse", "analysis", "analyse"}),
    frozenset({"data warehouse", "dwh", "datawarehouse", "data warehousing", "data lake"}),
    frozenset({"docker", "containerisation", "containerization", "container", "containers", "containerisierung"}),
    frozenset({"stakeholder", "stakeholders", "stakeholder management", "store managers", "managers", "fachbereich", "fachbereiche"}),
    frozenset({"python", "python3", "pandas", "numpy"}),
    frozenset({"software architecture", "system architecture", "softwarearchitektur", "systemarchitektur", "architektur"}),
    frozenset({"software development", "software engineering", "softwareentwicklung", "anwendungsentwicklung"}),
    frozenset({"backend", "backend development", "backend-entwicklung", "server-side", "serverseitig"}),
    frozenset({"frontend", "frontend development", "frontend-entwicklung", "web development", "webentwicklung"}),
    frozenset({"full stack", "full-stack", "fullstack", "full-stack-entwicklung", "fullstack-entwicklung"}),
    frozenset({"microservices", "microservice-architektur", "distributed systems", "verteilte systeme"}),
    frozenset({"requirements engineering", "requirements analysis", "anforderungsanalyse", "anforderungsmanagement"}),
    frozenset({"project management", "projektmanagement", "projektleitung"}),
    frozenset({"product management", "produktmanagement"}),
    frozenset({"it security", "cybersecurity", "information security", "it-sicherheit", "informationssicherheit", "datensicherheit"}),
    frozenset({"performance optimization", "performance-optimierung", "leistungsoptimierung"}),
    frozenset({"technical documentation", "technische dokumentation", "dokumentation", "documentation"}),
    frozenset({"process automation", "prozessautomatisierung", "automatisierung", "automation"}),
    frozenset({"object-oriented programming", "oop", "objektorientierte programmierung"}),
    frozenset({"customer support", "kundenbetreuung", "kundenberatung", "kundenkommunikation"}),
)  # fmt: skip

_TOKEN = re.compile(r"[\w#+./-]+", re.UNICODE)
_STEM_SUFFIXES = (
    "ations",
    "ation",
    "ings",
    "ing",
    "ers",
    "er",
    "ed",
    "es",
    "s",
    "ungen",
    "ung",
    "en",
)
_STOP = {
    "and",
    "und",
    "the",
    "for",
    "with",
    "mit",
    "von",
    "der",
    "die",
    "das",
    "of",
    "in",
    "im",
    "to",
    "a",
    "an",
    "or",
    "oder",
}


def _stem(token: str) -> str:
    word = token.casefold().strip("./-")
    for suffix in _STEM_SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def _whole_word(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?<![\w]){re.escape(phrase)}(?![\w])", text, re.IGNORECASE))


def similar_hit(term: str, text: str) -> str | None:
    """A word or phrase in `text` that stands for `term` without being the same wording.

    Three kinds of evidence, strongest first: a word of the same family (SQL and PostgreSQL),
    the same words in another form (automate and automating), and a near spelling
    (containerization and containerisation). Returns what was found, or None.
    """
    key = term.casefold().strip()
    canonical = canonical_skill(term)
    names = {key}
    if canonical:
        names |= {canonical.casefold(), *SYNONYMS.get(canonical, ())}
    for group in RELATED_GROUPS:
        if names & group:
            for phrase in sorted(group - names, key=len, reverse=True):
                if _whole_word(text, phrase):
                    return phrase
    words = [w for w in _TOKEN.findall(key) if w not in _STOP and len(w) >= 3]
    tokens = _TOKEN.findall(text.casefold())
    if words and any(len(w) >= 5 for w in words):
        stems = {_stem(t) for t in tokens}
        if all(_stem(w) in stems for w in words):
            return term
    if len(words) == 1 and len(words[0]) >= 7:
        for token in set(tokens):
            if len(token) >= 7 and SequenceMatcher(None, words[0], token).ratio() >= 0.88:
                return str(token)
    return None


# Deterministic German -> English skill and category translations (keys are lower-cased).
DE_TO_EN_SKILLS: dict[str, str] = {
    "maschinelles lernen": "Machine Learning",
    "künstliche intelligenz": "Artificial Intelligence",
    "ki": "AI",
    "ki-entwicklung": "AI Development",
    "datenanalyse": "Data Analysis",
    "datenmodellierung": "Data Modeling",
    "datenvisualisierung": "Data Visualization",
    "datenintegration": "Data Integration",
    "datenpipelines": "Data Pipelines",
    "datenpipeline": "Data Pipeline",
    "datentechnik": "Data Engineering",
    "datenbank": "Databases",
    "datenbanken": "Databases",
    "datenbankdesign": "Database Design",
    "datenbankentwicklung": "Database Development",
    "datenbankadministration": "Database Administration",
    "relationale datenbanken": "Relational Databases",
    "berichtswesen": "Reporting",
    "prognose": "Forecasting",
    "prognosen": "Forecasting",
    "softwarearchitektur": "Software Architecture",
    "systemarchitektur": "System Architecture",
    "architektur": "Architecture",
    "softwareentwicklung": "Software Development",
    "anwendungsentwicklung": "Application Development",
    "webentwicklung": "Web Development",
    "backend-entwicklung": "Backend Development",
    "frontend-entwicklung": "Frontend Development",
    "full-stack-entwicklung": "Full-Stack Development",
    "fullstack-entwicklung": "Full-Stack Development",
    "api-entwicklung": "API Development",
    "rest-schnittstelle": "REST API",
    "rest-schnittstellen": "REST APIs",
    "schnittstelle": "APIs",
    "schnittstellen": "APIs",
    "automatisierte tests": "Automated Testing",
    "testautomatisierung": "Test Automation",
    "qualitätssicherung": "Quality Assurance",
    "softwaretests": "Software Testing",
    "agil": "Agile",
    "agile methoden": "Agile Methodologies",
    "agile entwicklung": "Agile Development",
    "cloud-infrastruktur": "Cloud Infrastructure",
    "versionskontrolle": "Version Control",
    "versionsverwaltung": "Version Control",
    "containerisierung": "Containerization",
    "microservice-architektur": "Microservices Architecture",
    "verteilte systeme": "Distributed Systems",
    "anforderungsanalyse": "Requirements Analysis",
    "anforderungsmanagement": "Requirements Engineering",
    "projektmanagement": "Project Management",
    "projektleitung": "Project Leadership",
    "produktmanagement": "Product Management",
    "it-sicherheit": "IT Security",
    "informationssicherheit": "Information Security",
    "datensicherheit": "Data Security",
    "performance-optimierung": "Performance Optimization",
    "leistungsoptimierung": "Performance Optimization",
    "technische dokumentation": "Technical Documentation",
    "dokumentation": "Documentation",
    "prozessautomatisierung": "Process Automation",
    "automatisierung": "Automation",
    "objektorientierte programmierung": "Object-Oriented Programming",
    "kundenbetreuung": "Customer Support",
    "kundenberatung": "Client Consulting",
    "kundenkommunikation": "Client Communication",
    "programmiersprachen": "Programming Languages",
    "werkzeuge": "Tools",
    "methoden": "Methodologies",
    "sprachen": "Languages",
    "weitere kenntnisse": "Further skills",
    "fachbereiche": "Business Stakeholders",
    "fachbereich": "Business Stakeholders",
    "serverseitig": "Server-side",
}

_DE_CHARS = re.compile(r"[äöüßÄÖÜ]")
_DE_WORDS = re.compile(
    r"\b(?:und|für|mit|von|der|die|das|den|dem|des|im|am|bei|als|oder|zur|zum|über|nach|durch)\b",
    re.IGNORECASE,
)
_DE_SUFFIXES = re.compile(
    r"(?:entwicklung|architektur|sicherheit|modellierung|automatisierung|visualisierung|"
    r"integration|verwaltung|dokumentation|optimierung|betreuung|beratung|steuerung|"
    r"kenntnisse|fähigkeiten|erfahrung|schnittstelle[n]?|datenbank(?:en)?|programmierung|"
    r"forschung|datenanalyse|datentechnik|berichtswesen|projektmanagement|produktmanagement|"
    r"qualitätssicherung|anforderungs\w+|softwaretests?|versionskontrolle|containerisierung)",
    re.IGNORECASE,
)


def looks_german(text: str) -> bool:
    """True when a skill or phrase is clearly German rather than English/international tech."""
    s = text.strip()
    if not s:
        return False
    return bool(_DE_CHARS.search(s) or _DE_WORDS.search(s) or _DE_SUFFIXES.search(s))


def translate_skill_to_en(term: str) -> str:
    """Translate a known German skill/category into English; otherwise return cleaned term."""
    cleaned = term.strip()
    if not cleaned:
        return cleaned
    hit = DE_TO_EN_SKILLS.get(cleaned.casefold())
    if hit:
        return hit
    canon = canonical_skill(cleaned)
    if canon:
        return canon
    return cleaned
