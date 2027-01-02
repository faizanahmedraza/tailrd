import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tailrd.api.main import create_app
from tailrd.apply import build_preview, collect_answers, make_options, personal_available
from tailrd.config import Settings
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.profile import AnswerRecord
from tailrd.pipeline import assets_for
from tailrd.profile.answers import AnswersLog
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.render.context import Assets
from tailrd.render.engine import TemplateRegistry

ROOT = Path(__file__).parent.parent.parent
REG = TemplateRegistry()
TODAY = date(2026, 11, 10)
DE_JD = extract_jd((ROOT / "samples/jd_de.txt").read_text(encoding="utf-8"), None).jd
EN_JD = extract_jd((ROOT / "samples/jd_en.txt").read_text(encoding="utf-8"), None).jd
DE_PROFILE = set_value(
    set_value(parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8")), "personal.birth_date", "1990-01-31"),
    "personal.nationality", "deutsch",
)  # fmt: skip
ASSETS = Assets(Path("photo.jpg"), Path("sig.png"))


def test_defaults_per_language_layout_and_job() -> None:
    de = make_options(DE_PROFILE, DE_JD, REG, ASSETS, TODAY)
    assert (de.language, de.layout, de.include_photo, de.include_signature) == (
        "de",
        "lebenslauf_de",
        False,
        True,
    )
    assert de.place == "München" and de.date == TODAY and de.include_personal == set()
    en = make_options(DE_PROFILE, EN_JD, REG, ASSETS, TODAY)
    assert (en.language, en.layout, en.include_photo, en.include_signature) == (
        "en",
        "international_en",
        False,
        False,
    )


def test_overrides_and_personal_opt_in() -> None:
    o = make_options(
        DE_PROFILE, DE_JD, REG, ASSETS, TODAY, language="both", layout="lebenslauf_de", photo=True, place="  Berlin ",
        on_date=date(2027, 1, 2), personal={"birth_date", "marital_status"}, interests=True,  # type: ignore[arg-type]
        attachments=["Lebenslauf", " ", "Zeugnisse"], start_date="1. März",
    )  # fmt: skip
    assert (
        o.language == "both"
        and o.include_photo is True
        and o.place == "Berlin"
        and o.date == date(2027, 1, 2)
    )
    assert o.include_personal == {
        "birth_date"
    }  # marital status has no value, so it cannot be included
    assert (
        o.attachments == ["Lebenslauf", "Zeugnisse"]
        and o.start_date == "1. März"
        and o.include_interests
    )
    ats = make_options(
        DE_PROFILE,
        DE_JD,
        REG,
        ASSETS,
        TODAY,
        layout="ats_safe",
        photo=True,
        personal={"birth_date"},
    )  # type: ignore[arg-type]
    assert (
        ats.include_photo is False
        and ats.include_signature is False
        and ats.include_personal == set()
    )


def test_personal_fields_listed_only_when_available_and_allowed() -> None:
    assert personal_available(DE_PROFILE, REG, "lebenslauf_de") == ["birth_date", "nationality"]
    assert personal_available(DE_PROFILE, REG, "ats_safe") == []
    assert personal_available(DE_PROFILE, REG, "international_en") == []


def test_collect_answers_respects_consent(tmp_path: Path) -> None:
    log = AnswersLog(tmp_path / "answers.json")
    log.record("tool:docker", "Docker?", "Yes, 2 years", save_to_profile=True)
    log.record("tool:redis", "Redis?", "Used once", save_to_profile=False)
    log.record("tool:kubernetes", "Kubernetes?", None, status="skipped")
    this_job = [
        AnswerRecord(
            id="x",
            question_key="tool:redis",
            question="Redis?",
            answer="Used once",
            status="answered",
        )
    ]
    inputs = collect_answers(log, this_job)
    assert dict(inputs.answers) == {"Docker?": "Yes, 2 years", "Redis?": "Used once"}
    assert inputs.known_gaps == {"tool:kubernetes"}
    later = collect_answers(log)  # the unsaved answer is gone for the next job
    assert dict(later.answers) == {"Docker?": "Yes, 2 years"}


def test_preview_is_what_is_sent_and_private() -> None:
    o = make_options(DE_PROFILE, DE_JD, REG, ASSETS, TODAY, language="both")
    shown, requests = build_preview(DE_PROFILE, DE_JD, o, [("Kubernetes?", "Ja, 1 Jahr")])
    assert len(requests) == 4 and all(r.user in shown and r.system in shown for r in requests)
    assert "Confirmed by the candidate" in shown and "Rheinwerk Logistik GmbH" in shown
    for secret in (
        "Lena Schneider",
        "lena.schneider@example.de",
        "2345678",
        "Lindenstraße",
        "1990",
        "deutsch",
    ):
        assert secret not in shown


# ---- web flow ----------------------------------------------------------------------------------
CV_REPLY = {
    "summary": "Softwareentwicklerin mit 5 Jahren Erfahrung in Backend-Entwicklung für Logistiksysteme.", "summary_sources": ["summary"],
    "experience": [{"id": "exp-1", "relevance": 0.9, "bullets": [{"text": "Entwicklung von REST-Schnittstellen mit Python und FastAPI für die Sendungsverfolgung.", "source_ids": ["exp-1.b1"]}]}],
    "education": [{"id": "edu-1"}], "projects": [], "skills": ["Python", "FastAPI", "PostgreSQL"], "certifications": ["cert-1"],
}  # fmt: skip
LETTER_DE = [
    "Die Isarwerk Software GmbH baut Programme für Lager und Transport, und die Stelle als Backend-Entwickler (m/w/d) Logistiksoftware setzt genau dort an, wo ich seit fünf Jahren arbeite. Bei der Rheinwerk Logistik GmbH in München entwickle ich Schnittstellen für die Sendungsverfolgung, und diese Erfahrung möchte ich in Ihr Team einbringen.",
    "Dort habe ich mit Python und FastAPI REST-Schnittstellen für die Sendungsverfolgung gebaut. Besonders wichtig war mir, dass die Abfragen schnell bleiben: Die Antwortzeit einer Kernabfrage sank von 1,8 s auf 0,4 s, nachdem ich die Indexierung in PostgreSQL überarbeitet hatte. Ihre Ausschreibung nennt Python und PostgreSQL, und beides nutze ich jeden Tag.",
    "Für das Team habe ich auch automatisierte Tests mit pytest und GitLab CI eingeführt. Seitdem fallen Fehler auf, bevor sie in Produktion gehen, und das Team kann Änderungen ruhiger ausliefern. Als Werkstudentin bei der Alpenbyte Software habe ich zuvor ein internes Verwaltungswerkzeug in Java gepflegt und dabei gelernt, fremden Code zu lesen.",
    "Ich spreche gern mit Ihnen darüber, wie ich Ihre Schnittstellen und Ihr Testkonzept weiterentwickeln kann.",
]
SRC = [
    ["summary", "exp-1", "exp-2"],
    ["exp-1.b1", "exp-1.b2"],
    ["exp-1.b3", "exp-2.b1", "exp-2"],
    [],
]


def llm() -> FakeLlmClient:
    def handler(req: LlmRequest) -> str:
        if "tailor a candidate's CV" in req.system:
            return json.dumps(CV_REPLY)
        return json.dumps(
            {"paragraphs": [{"text": t, "source_ids": SRC[i]} for i, t in enumerate(LETTER_DE)]}
        )

    return FakeLlmClient(handler)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp_path / "data"),
        TAILRD_OUTPUT_DIR=str(tmp_path / "out"),
    )
    store = ProfileStore(settings.profile_dir)
    store.assets_dir.mkdir(parents=True)
    Image.new("RGB", (300, 400), (150, 160, 170)).save(store.assets_dir / "photo.jpg")
    Image.new("RGBA", (450, 150), (0, 0, 0, 0)).save(store.assets_dir / "signature.png")
    profile = set_value(
        set_value(DE_PROFILE, "personal.photo_file", "photo.jpg"),
        "personal.signature_file",
        "signature.png",
    )
    store.save(profile)
    assert assets_for(profile, store).photo is not None
    with TestClient(create_app(settings, llm=llm()), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def start(client: TestClient) -> str:
    r = client.post("/jobs/analyze", data={"text": DE_JD.raw_text})
    sid = str(r.url).rsplit("/", 1)[-1]
    r = client.post(
        f"/jobs/{sid}/answers",
        data={"answer_0": "EU citizen", "save_0": "1", "skip_1": "1", "answer_2": "30 Kollegen"},
    )
    assert "Continue to options" in r.text
    return sid


def test_options_page_explains_choices_and_shows_the_payload(client: TestClient) -> None:
    sid = start(client)
    r = client.get(f"/jobs/{sid}/options")
    assert r.status_code == 200
    for text in ("Same as the job (German)", "A photo is optional", "This job asks for no photo", "Personal details",
                 "Date of birth", "Show exactly what is sent", "Never sent: your photo, signature, name", "Lebenslauf (DE)"):  # fmt: skip
        assert text in r.text, text
    assert "Lena Schneider" not in r.text.split("Show exactly what is sent")[1]


def test_generate_shows_report_and_serves_pdfs(client: TestClient, tmp_path: Path) -> None:
    sid = start(client)
    r = client.post(
        f"/jobs/{sid}/generate",
        data={"language": "auto", "layout": "", "photo": "", "signature": "1", "place": "München", "date": "2026-11-07",
              "personal": ["birth_date"], "attachments": "Lebenslauf, Zeugnisse", "use_ai": "1"},
    )  # fmt: skip
    assert r.status_code == 200, r.text[:500]
    for text in (
        "Apply recommendation",
        "ATS score",
        "Interview chance",
        "Next steps",
        "Gaps to address honestly",
        "Your files",
    ):
        assert text in r.text, text
    out = tmp_path / "out"
    import re

    assert re.search(r"ATS score: \d+ / 100", r.text)
    assert re.search(r"Keyword match: (Low|Medium|High)</h3>", r.text)
    assert re.search(r"Apply recommendation: <strong>(Strong Yes|Yes|Maybe|No)</strong>", r.text)
    assert (out / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").is_file() and (
        out / "Isarwerk-Software-GmbH" / "CoverLetter_Lena_Schneider.pdf"
    ).is_file()
    link = next(ln for ln in r.text.splitlines() if "/files/" in ln and "CV_" in ln)
    index = link.split("/files/")[1].split('"')[0]
    pdf = client.get(f"/jobs/{sid}/files/{index}")
    assert (
        pdf.status_code == 200
        and pdf.headers["content-type"] == "application/pdf"
        and pdf.content.startswith(b"%PDF")
    )
    assert client.get(f"/jobs/{sid}/files/999").status_code == 404
    assert client.get(f"/jobs/{sid}/files/-1").status_code in (404, 422)
    from tailrd.render.pdf import analyse_pdf

    text = analyse_pdf((out / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()).text
    assert (
        "Geburtsdatum: 31.01.1990" in text and "Staatsangeh÷rigkeit" not in text
    )  # only the ticked field
    assert "30 Kollegen" not in (tmp_path / "data" / "profile" / "profile.json").read_text(
        encoding="utf-8"
    )


def test_the_letter_alone_is_written_again_from_the_report(
    client: TestClient, tmp_path: Path
) -> None:
    sid = start(client)
    r = client.post(f"/jobs/{sid}/generate", data={"language": "auto"})  # no AI
    assert "not ready to send" in r.text and "Write only the letter again" in r.text
    company = tmp_path / "out" / "Isarwerk-Software-GmbH"
    cv, letter = company / "CV_Lena_Schneider.pdf", company / "CoverLetter_Lena_Schneider.pdf"
    before = cv.read_bytes(), letter.read_bytes()
    r = client.post(f"/jobs/{sid}/report/letter")
    assert r.status_code == 200 and "not ready to send" not in r.text
    assert "plain template" not in r.text  # the old letter's warning is gone too
    assert cv.read_bytes() == before[0] and letter.read_bytes() != before[1]


def test_a_reviewers_wording_is_applied_from_the_report(client: TestClient, tmp_path: Path) -> None:
    bullet = CV_REPLY["experience"][0]["bullets"][0]["text"]  # type: ignore[index]
    better = "REST-Schnittstellen mit Python und FastAPI für die Sendungsverfolgung entwickelt."
    last = LETTER_DE[-1]
    notes = [
        {"where": "CV", "issue": "x", "suggestion": "x", "rewrite": better, "replaces": bullet},
        {"where": "Letter", "issue": "x", "suggestion": "x", "replaces": last,
         "rewrite": "Gern zeige ich Ihnen in einem Gespräch, wie ich Ihr Testkonzept weiterentwickeln kann."},
    ]  # fmt: skip
    writer = client.app.state.llm  # type: ignore[attr-defined]
    calls: list[str] = []

    def handler(req: LlmRequest) -> str:
        calls.append(req.user)
        if "Review the application below" in req.user:
            return json.dumps({"notes": notes})
        return str(writer._handler(req))

    client.app.state.llm = FakeLlmClient(handler)  # type: ignore[attr-defined]
    sid = start(client)
    form = {"language": "de", "date": "2026-11-07", "use_ai": "1", "review": "1"}
    r = client.post(f"/jobs/{sid}/generate", data=form)
    assert r.text.count("Use this wording</button>") == 6  # two notes from each of three critics
    company = tmp_path / "out" / "Isarwerk-Software-GmbH"
    cv, letter = company / "CV_Lena_Schneider.pdf", company / "CoverLetter_Lena_Schneider.pdf"
    first_cv, first_letter, asked = cv.read_bytes(), letter.read_bytes(), len(calls)

    r = client.post(f"/jobs/{sid}/report/note", data={"lang": "de", "note": "0"})
    assert r.status_code == 200 and "Now in your documents" in r.text
    assert r.text.count("Use this wording</button>") == 3  # the letter notes; the bullet is done
    from tailrd.render.pdf import analyse_pdf

    def text(pdf: Path) -> str:
        return " ".join(analyse_pdf(pdf.read_bytes()).text.split())

    assert better in text(cv) and bullet not in text(cv)
    assert "Sendungsverfolgung" in text(letter) and last in text(letter)

    r = client.post(f"/jobs/{sid}/report/note", data={"lang": "de", "note": "1"})
    assert r.status_code == 200 and r.text.count("Now in your documents") == 2
    assert "Gern zeige ich Ihnen" in text(letter) and last not in text(letter)
    assert better in text(cv)  # the first change is still there
    assert len(calls) == asked  # no AI call

    now = cv.read_bytes(), letter.read_bytes()
    assert now[0] != first_cv and now[1] != first_letter
    for note in ("0", "2", "99"):  # done already, its passage is gone, no such note
        r = client.post(f"/jobs/{sid}/report/note", data={"lang": "de", "note": note})
        assert "Use this wording" not in r.text
    assert (cv.read_bytes(), letter.read_bytes()) == now


def test_cv_only_button_writes_no_letter_and_forms_lock_the_page(
    client: TestClient, tmp_path: Path
) -> None:
    sid = start(client)
    page = client.get(f"/jobs/{sid}/options").text
    assert "Create CV only" in page and "Create CV and cover letter" in page
    assert "data-lock-page" in page
    r = client.post(
        f"/jobs/{sid}/generate", data={"language": "de", "date": "2026-11-07", "documents": "cv"}
    )
    assert r.status_code == 200 and "data-lock-page" in r.text  # the report's forms lock too
    company = tmp_path / "out" / "Isarwerk-Software-GmbH"
    assert (company / "CV_Lena_Schneider.pdf").is_file()
    assert not (company / "CoverLetter_Lena_Schneider.pdf").exists()
    assert not [p for p in (tmp_path / "out").iterdir() if p.is_file()]
    assert "CoverLetter_" not in r.text  # not listed, not offered for preview


def test_progress_lists_the_real_steps_of_a_run(client: TestClient) -> None:
    sid = start(client)
    assert client.get(f"/jobs/{sid}/progress").json() == {"steps": []}
    r = client.post(f"/jobs/{sid}/generate", data={"language": "de", "date": "2026-11-07"})
    assert r.status_code == 200
    steps = client.get(f"/jobs/{sid}/progress").json()["steps"]
    assert steps[0] == "Writing CV" and "Rendering cover letter" in steps
    assert steps[-1] == "Saving files"
    assert client.get("/jobs/no-such-job/progress").json() == {"steps": []}


def test_missing_skills_are_added_together_and_the_same_run_folder_is_rewritten(
    client: TestClient, tmp_path: Path
) -> None:
    import re

    from tailrd.render.pdf import analyse_pdf

    sid = start(client)
    r = client.post(f"/jobs/{sid}/generate", data={"language": "de", "date": "2026-11-07"})
    assert r.status_code == 200 and "I have this" in r.text
    assert r.text.count("Add ticked keywords and regenerate") == 1  # one button for all
    keywords = re.findall(r'name="name" value="([^"]+)"', r.text)
    assert keywords
    out = tmp_path / "out"
    folders = sorted(p for p in out.glob("*/*") if p.is_dir())
    before = (out / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()
    profile_file = tmp_path / "data" / "profile" / "profile.json"
    n = len(keywords)

    def form(have: list[str], **over: list[str]) -> dict[str, list[str]]:
        data = {
            "name": keywords, "years": [""] * n, "level": [""] * n, "category": [""] * n,
            "scope": ["application"] * n, "have": have,
        }  # fmt: skip
        data.update(over)
        return data

    first = keywords[0]
    r = client.post(
        f"/jobs/{sid}/report/skill",
        data=form([first], years=["2"] + [""] * (n - 1), level=["Advanced"] + [""] * (n - 1)),
    )
    assert r.status_code == 200 and "Added for this application only" in r.text
    assert sorted(p for p in out.glob("*/*") if p.is_dir()) == folders  # the same folder
    after = (out / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()
    assert after != before
    assert first.casefold() in analyse_pdf(after).text.casefold()
    assert f'"{first}"' not in profile_file.read_text(encoding="utf-8")  # not saved

    r = client.post(
        f"/jobs/{sid}/report/skill",
        data=form([first], scope=["profile"] + ["application"] * (n - 1)),
    )
    assert r.status_code == 200
    assert f'"{first}"' in profile_file.read_text(encoding="utf-8")
    assert sorted(p for p in out.glob("*/*") if p.is_dir()) == folders

    r = client.post(f"/jobs/{sid}/report/skill", data=form([first], years=["lots"] * n))
    assert r.status_code == 400 and "number" in r.text and first in r.text
    r = client.post(f"/jobs/{sid}/report/skill", data=form([]))
    assert r.status_code == 400 and "Tick the keywords" in r.text


def test_adding_a_skill_needs_a_finished_run(client: TestClient) -> None:
    sid = start(client)
    r = client.post(f"/jobs/{sid}/report/skill", data={"name": ["Rust"], "have": ["Rust"]})
    assert r.url.path == f"/jobs/{sid}"


def test_generate_rejects_bad_input_in_plain_words(client: TestClient) -> None:
    sid = start(client)
    r = client.post(f"/jobs/{sid}/generate", data={"language": "fr"})
    assert r.status_code == 400 and "German, English or both" in r.text
    r = client.post(f"/jobs/{sid}/generate", data={"language": "de", "date": "7th of May"})
    assert r.status_code == 400 and "2026-11-07" in r.text
    assert client.get("/jobs/nope/options").url.path == "/jobs/new"


def test_report_needs_a_finished_run(client: TestClient) -> None:
    sid = start(client)
    assert client.get(f"/jobs/{sid}/report").url.path == f"/jobs/{sid}"
    assert (
        client.post(f"/jobs/{sid}/generate", data={}, headers={"x-tailrd-token": "bad"}).status_code
        == 403
    )


def test_unsupported_claims_are_left_out_of_the_letter_with_a_warning(
    client: TestClient, tmp_path: Path
) -> None:
    fabricated = [t.replace("fünf Jahren", "17 Jahren") for t in LETTER_DE]
    fabricated[1] += " Ich habe das Team von 250 Personen geleitet."

    def handler(req: LlmRequest) -> str:
        if "tailor a candidate's CV" in req.system:
            return json.dumps(CV_REPLY)
        return json.dumps(
            {"paragraphs": [{"text": t, "source_ids": SRC[i]} for i, t in enumerate(fabricated)]}
        )

    client.app.state.llm = FakeLlmClient(handler)  # type: ignore[attr-defined]
    sid = start(client)
    r = client.post(
        f"/jobs/{sid}/generate", data={"language": "de", "use_ai": "1", "date": "2026-11-07"}
    )
    assert r.status_code == 200
    assert "claims your facts do not back were left out" in r.text and "250" in r.text
    from tailrd.render.pdf import analyse_pdf

    letter = analyse_pdf(
        (
            tmp_path / "out" / "Isarwerk-Software-GmbH" / "CoverLetter_Lena_Schneider.pdf"
        ).read_bytes()
    ).text
    assert "250 Personen" not in letter and "17 Jahren" not in letter


def test_a_question_is_answered_within_the_limit_on_the_report(client: TestClient) -> None:
    answer = LETTER_DE[1].split(". ")[0] + "."
    refreshed = LETTER_DE[2].split(". ")[0] + "."
    active_answer = answer
    active_src = SRC[1]
    answer_calls = 0

    def handler(req: LlmRequest) -> str:
        nonlocal answer_calls
        if "multiple questions" in req.system:
            answer_calls += 1
            return json.dumps(
                {
                    "answers": [
                        {"index": 1, "text": active_answer, "source_ids": active_src},
                        {"index": 2, "text": active_answer, "source_ids": active_src},
                    ]
                }
            )
        if "answer one question" in req.system:
            answer_calls += 1
            return json.dumps({"text": active_answer, "source_ids": active_src})
        if "tailor a candidate's CV" in req.system:
            return json.dumps(CV_REPLY)
        return json.dumps(
            {"paragraphs": [{"text": t, "source_ids": SRC[i]} for i, t in enumerate(LETTER_DE)]}
        )

    client.app.state.llm = FakeLlmClient(handler)  # type: ignore[attr-defined]
    sid = start(client)
    r = client.post(
        f"/jobs/{sid}/generate", data={"language": "de", "use_ai": "1", "date": "2026-11-07"}
    )
    assert r.status_code == 200 and "Questions from the form" in r.text
    question = {"question": "Warum möchten Sie bei uns arbeiten?", "limit": "300"}
    r = client.post(f"/jobs/{sid}/report/question", data=question)
    assert r.status_code == 200 and f"{len(answer)} / 300 characters" in r.text
    assert answer in r.text and "Warum möchten Sie bei uns arbeiten?" in r.text
    r = client.post(f"/jobs/{sid}/report/question", data={**question, "limit": "lots"})
    assert r.status_code == 400 and "whole number" in r.text
    r = client.post(f"/jobs/{sid}/report/question", data={**question, "limit": "5"})
    assert r.status_code == 400 and "between 50 and 10000" in r.text
    r = client.post(f"/jobs/{sid}/report/question/0/delete")
    assert "characters</span>" not in r.text

    # Multiple questions on the report page are answered in 1 single AI call
    calls_before = answer_calls
    r = client.post(
        f"/jobs/{sid}/report/question",
        data={
            "question": ["Warum möchten Sie bei uns arbeiten?", "Erzählen Sie mehr über sich."],
            "limit": ["300", ""],
            "notes": ["", ""],
        },
    )
    assert r.status_code == 200
    assert answer_calls == calls_before + 1
    assert "Erzählen Sie mehr über sich." in r.text
    assert "Regenerate all (2)" in r.text

    # Regenerate a single saved answer on the report page with an updated character limit
    active_answer = refreshed
    active_src = SRC[2]
    calls_before = answer_calls
    assert 'id="qa-limit-q-1"' in r.text
    r = client.post(
        f"/jobs/{sid}/report/question/regenerate",
        data={"answer_id": "q-1", "limit": "550"},
    )
    assert r.status_code == 200
    assert answer_calls == calls_before + 1
    assert refreshed in r.text and answer in r.text  # q-1 updated, q-2 still original
    assert "/ 550 characters" in r.text

    # Clearing the limit on the report page makes it open-ended again
    r = client.post(
        f"/jobs/{sid}/report/question/regenerate",
        data={"answer_id": "q-1", "limit": "", "limit_set": "1"},
    )
    assert r.status_code == 200 and "/ 550 characters" not in r.text

    # Regenerate all saved answers on the report page in 1 batched AI call
    calls_before = answer_calls
    r = client.post(f"/jobs/{sid}/report/question/regenerate", data={})
    assert r.status_code == 200
    assert answer_calls == calls_before + 1
    assert r.text.count(refreshed) >= 2 and answer not in r.text


def test_options_offer_collapsed_cv_and_letter_pickers_and_use_the_choice(
    client: TestClient, tmp_path: Path
) -> None:
    sid = start(client)
    page = client.get(f"/jobs/{sid}/options").text
    assert page.count('<details class="layout-details"') == 2 and 'layout-details" open' not in page
    assert page.count('name="layout"') == 8 and page.count('name="letter_layout"') == 4
    assert "Cover letter layout:" in page and "/layouts/letter/modern_letter/preview.png" in page
    assert 'value="din5008_de" checked' in page  # German job: the standard German letter

    r = client.post(
        f"/jobs/{sid}/generate",
        data={
            "language": "de",
            "layout": "",
            "letter_layout": "minimal_letter",
            "date": "2026-11-07",
        },
    )
    assert r.status_code == 200, r.text[:300]
    from tailrd.render.pdf import analyse_pdf

    letter = analyse_pdf(
        (
            tmp_path / "out" / "Isarwerk-Software-GmbH" / "CoverLetter_Lena_Schneider.pdf"
        ).read_bytes()
    )
    assert letter.pages == 1 and "·" in letter.text  # the minimal letter's one-line sender header


def test_options_offer_one_page_choice_and_word_by_default(client: TestClient) -> None:
    sid = start(client)
    page = client.get(f"/jobs/{sid}/options").text
    assert 'name="one_page" value="1">' in page  # unticked: the CV may run longer
    assert 'name="docx" value="1" checked' in page
    assert 'name="font_size"' in page and "Layout default" in page


def test_regenerating_updates_the_application_and_the_report_links_every_step(
    client: TestClient, tmp_path: Path
) -> None:
    from tailrd.tracker.repo import TrackerRepo

    sid = start(client)
    data = {"language": "de", "date": "2026-11-07", "font_size": "11"}
    first = client.post(f"/jobs/{sid}/generate", data=data)
    assert f'href="/jobs/{sid}/options"' in first.text and f'href="/jobs/{sid}"' in first.text
    assert "Interview preparation" in first.text and "LinkedIn headline" not in first.text
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    [entry] = repo.list_all()
    assert entry.id is not None
    repo.set_status(entry.id, "applied", date(2026, 11, 7))
    again = client.post(f"/jobs/{sid}/generate", data=data)
    [only] = repo.list_all()
    assert only.id == entry.id and only.status == "applied"
    assert "no second entry was added" in again.text


def test_generate_writes_directly_to_wsl_destination_and_keeps_local_output_clean(
    client: TestClient, tmp_path: Path
) -> None:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    dest = tmp_path / "copy"
    settings.link_dir = str(dest)
    sid = start(client)
    r = client.post(
        f"/jobs/{sid}/generate",
        data={"language": "de", "date": "2026-11-07", "docx": "1"},
    )
    assert r.status_code == 200, r.text[:300]
    # Files go directly to the WSL destination; nothing is left in local output/.
    assert (dest / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.docx").is_file()
    assert (
        dest / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf"
    ).stat().st_size > 1000  # real files, not empty links
    assert not any(p.is_file() for p in (tmp_path / "out").rglob("*"))
    assert not any(p.is_symlink() for p in dest.rglob("*"))
    assert "Saved directly to your output destination" in r.text
    # A newly generated application starts in tracker status 'draft' and shows in In progress until applied.
    home_html = client.get("/").text
    assert "1 ready to apply" in home_html and "Ready to apply" in home_html
    tracker_html = client.get("/tracker").text
    assert "1 ready to apply" in tracker_html and "/tracker/1/files/" in tracker_html
    # Clicking Continue on a generated draft application reopens Fit report & PDFs even after restart.
    client.app.state.jobs.clear()  # type: ignore[attr-defined]
    resumed = client.post("/tracker/1/resume")
    assert resumed.status_code == 200 and resumed.url.path.endswith("/report")
    assert "ATS score:" in resumed.text and "Your files" in resumed.text


def test_strict_cv_mode_asks_the_model_only_for_the_letter(client: TestClient) -> None:
    sid = start(client)
    page = client.get(f"/jobs/{sid}/options").text
    assert 'name="cv_mode" value="tailored" checked' in page and 'value="strict"' in page
    llm = client.app.state.llm  # type: ignore[attr-defined]
    before = len(llm.requests)
    r = client.post(
        f"/jobs/{sid}/generate",
        data={"language": "de", "date": "2026-11-07", "use_ai": "1", "cv_mode": "strict"},
    )
    assert r.status_code == 200, r.text[:300]
    sent = llm.requests[before:]
    assert sent and not any("tailor a candidate's CV" in q.system for q in sent)
    assert "copy of your profile" in r.text  # the report warns the CV was not tailored
    client.app.state.settings.cv_mode = "strict"  # type: ignore[attr-defined]
    assert 'name="cv_mode" value="strict" checked' in client.get(f"/jobs/{sid}/options").text


def test_options_page_grid_certifications_and_signature_choices(
    client: TestClient, tmp_path: Path
) -> None:
    from tailrd.render.pdf import analyse_pdf

    sid = start(client)
    page = client.get(f"/jobs/{sid}/options").text
    rows = re.findall(r'<details class="fold[^"]*" id="(opt-[a-z]+)"', page)
    assert rows[:4] == ["opt-language", "opt-media", "opt-date", "opt-layout"]
    assert "opt-content" in rows and rows[-1] == "opt-sent"
    assert not re.search(r'id="opt-[a-z]+" data-fold open', page)  # the defaults fit most jobs
    assert 'name="certifications" value="1" checked' in page
    assert 'name="signature"' in page and 'name="letter_signature"' in page
    assert "German CV and letter" not in page
    base = {
        "language": "de",
        "date": "2026-11-07",
        "signatures_shown": "1",
        "certifications_shown": "1",
    }
    client.post(f"/jobs/{sid}/generate", data={**base, "certifications": "1"})
    kept = analyse_pdf(
        (tmp_path / "out" / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()
    ).text
    client.post(f"/jobs/{sid}/generate", data=base)  # certifications box left unticked
    dropped = analyse_pdf(
        (tmp_path / "out" / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").read_bytes()
    ).text
    assert "AWS Certified" in kept and "AWS Certified" not in dropped
