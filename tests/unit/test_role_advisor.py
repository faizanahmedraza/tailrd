"""Unit tests for best-fit role suggestions and DE/EN Master CV generation."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.generate.role_advisor import (
    SuggestedRole,
    generate_master_cv,
    list_master_cvs,
    load_suggestions,
    save_suggestions,
    suggest_roles,
)
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.profile import (
    Address,
    Bullet,
    Contact,
    Education,
    Experience,
    LanguageSkill,
    PartialDate,
    Profile,
    Skill,
)
from tailrd.profile.store import ProfileStore


def _sample_profile() -> Profile:
    return Profile(
        contact=Contact(
            full_name="Alex Morgan",
            email="alex@example.com",
            phone="+49 170 0000000",
            address=Address(city="Munich", country="Germany"),
        ),
        summary="Backend and AI engineer building production Python services.",
        experience=[
            Experience(
                id="exp-1",
                company="Isarwerk GmbH",
                title="AI Software Engineer",
                start=PartialDate(year=2023, month=1),
                bullets=[Bullet(text="Built FastAPI services and ML anomaly detection pipelines.")],
                technologies=["Python", "FastAPI", "PostgreSQL", "Docker"],
            )
        ],
        education=[
            Education(
                id="edu-1",
                institution="TU Munich",
                degree="M.Sc.",
                field="Computer Science",
                start=PartialDate(year=2020, month=10),
                end=PartialDate(year=2022, month=9),
            )
        ],
        skills=[
            Skill(name="Python", category="Backend"),
            Skill(name="FastAPI", category="Backend"),
            Skill(name="PostgreSQL", category="Data"),
            Skill(name="Docker", category="Cloud"),
        ],
        languages=[
            LanguageSkill(language="English", level="C1"),
            LanguageSkill(language="German", level="B2"),
        ],
    )


def test_suggest_roles_with_llm_and_persistence(tmp_path: Path) -> None:
    profile = _sample_profile()
    reply = json.dumps(
        {
            "roles": [
                {
                    "title_en": "AI Engineer",
                    "title_de": "KI-Ingenieur",
                    "fit_level": "strong",
                    "seniority": "mid",
                    "why_fit": "Strong Python, FastAPI, and ML anomaly detection experience.",
                    "matching_skills": ["Python", "FastAPI", "Docker"],
                    "focus_areas": ["ML pipelines", "Production APIs"],
                    "gaps_to_watch": ["Kubernetes"],
                },
                {
                    "title_en": "Backend Python Developer",
                    "title_de": "Backend-Entwickler Python",
                    "fit_level": "good",
                    "seniority": "mid",
                    "why_fit": "Hands-on backend delivery with FastAPI and PostgreSQL.",
                    "matching_skills": ["Python", "FastAPI", "PostgreSQL"],
                    "focus_areas": ["API design"],
                },
            ]
        }
    )
    fake = FakeLlmClient(lambda _req: reply)
    res = suggest_roles(profile, fake)
    assert res.source == "llm"
    assert len(res.roles) == 2
    assert res.roles[0].title_en == "AI Engineer"
    assert res.roles[0].title_de == "KI-Ingenieur"
    # Privacy: personal contact info is never sent
    sent = fake.requests[0].user
    assert "alex@example.com" not in sent and "Alex Morgan" not in sent

    save_suggestions(tmp_path, res)
    loaded = load_suggestions(tmp_path)
    assert loaded is not None and len(loaded.roles) == 2


def test_suggest_roles_without_llm_falls_back_to_rules() -> None:
    res = suggest_roles(_sample_profile(), None)
    assert res.source == "rules"
    assert res.roles and res.roles[0].title_en == "AI Software Engineer"


def test_generate_master_cv_both_languages_and_web_routes(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "output"
    settings = Settings(
        _env_file=None,
        TAILRD_DATA_DIR=str(data_dir),
        TAILRD_OUTPUT_DIR=str(out_dir),
        TAILRD_LLM_PROVIDER="fake",
    )
    store = ProfileStore(settings.profile_dir)
    profile = _sample_profile()
    store.save(profile)

    role = SuggestedRole(
        title_en="AI Engineer",
        title_de="KI-Ingenieur",
        fit_level="strong",
        seniority="mid",
        why_fit="Direct match to Python and ML experience.",
        matching_skills=["Python", "FastAPI", "Docker"],
        focus_areas=["ML anomaly detection"],
    )
    result = generate_master_cv(
        profile,
        role,
        settings,
        llm=None,
        language="both",
        include_docx=True,
        store=store,
    )
    names = sorted(p.name for p in result.files)
    assert names == [
        "Alex_Morgan_CV_AI-Engineer_EN.docx",
        "Alex_Morgan_CV_AI-Engineer_EN.pdf",
        "Alex_Morgan_CV_KI-Ingenieur_DE.docx",
        "Alex_Morgan_CV_KI-Ingenieur_DE.pdf",
    ]
    listed = list_master_cvs(out_dir)
    assert len(listed) == 1 and listed[0]["slug"] == "AI-Engineer"

    # Web routes: GET /roles, POST /roles/suggest, GET /roles/files/...
    fake_llm = FakeLlmClient(
        lambda _req: json.dumps(
            {
                "roles": [
                    {
                        "title_en": "AI Engineer",
                        "title_de": "KI-Ingenieur",
                        "fit_level": "strong",
                        "seniority": "mid",
                        "why_fit": "Strong Python & ML match.",
                        "matching_skills": ["Python", "FastAPI"],
                    }
                ]
            }
        )
    )
    with TestClient(create_app(settings, llm=fake_llm), follow_redirects=True) as client:
        client.headers["x-tailrd-token"] = client.app.state.token  # type: ignore[attr-defined]
        page = client.get("/roles")
        assert page.status_code == 200
        assert "Best-fit roles" in page.text
        assert "Alex_Morgan_CV_AI-Engineer_EN.pdf" in page.text

        suggested = client.post("/roles/suggest", data={"use_ai": "1"})
        assert suggested.status_code == 200
        assert "AI Engineer" in suggested.text and "KI-Ingenieur" in suggested.text
        assert "Master CV ready" in suggested.text
        assert "Alex_Morgan_CV_AI-Engineer_EN.pdf" in suggested.text

        gen = client.post(
            "/roles/master-cv",
            data={
                "role_index": "0",
                "language": "en",
                "include_docx": "1",
                "include_certifications": "1",
                "use_ai": "0",
            },
        )
        assert gen.status_code == 200
        assert "Generated Master CV" in gen.text

        pdf_resp = client.get("/roles/files/AI-Engineer/Alex_Morgan_CV_AI-Engineer_EN.pdf")
        assert pdf_resp.status_code == 200
        assert pdf_resp.headers["content-type"] == "application/pdf"
        assert pdf_resp.content.startswith(b"%PDF-")

        bad = client.get("/roles/files/AI-Engineer/nonexistent.pdf")
        assert bad.status_code == 404
