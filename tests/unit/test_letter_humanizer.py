import json
from pathlib import Path

import pytest

from tailrd.errors import VerificationError
from tailrd.generate.humanizer import (
    MAX_WORDS,
    MIN_WORDS,
    fix_dashes,
    posting_phrases,
    rewrite_flagged_sentences,
    scan,
    scan_copied,
    scan_phrases,
    words,
)
from tailrd.generate.letter_writer import check_constraints, write_letter
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.llm.payload import build_ledger
from tailrd.profile.rules import parse_with_rules

ROOT = Path(__file__).parent.parent.parent
EN_PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
DE_PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
EN_JD = extract_jd((ROOT / "samples/jd_en.txt").read_text(encoding="utf-8"), None).jd
DE_JD = extract_jd((ROOT / "samples/jd_de.txt").read_text(encoding="utf-8"), None).jd

GOOD = [
    "Northwind Analytics gives retail chains a clear view of shopper behaviour, and the Senior Data "
    "Analyst role puts that work in front of grocery clients. That is close to what I have done for the last "
    "four years in retail analytics, first at Northfield Logistics and now at BrightMart Ltd, where I turn "
    "sales data into reports that store managers actually use. I would like to bring that experience to your "
    "team in London.",
    "At BrightMart I built weekly sales dashboards in Power BI that 12 store managers use every week. The work "
    "started with a mess. Three source systems, one for the tills, one for customer records and one for "
    "inventory, did not agree with each other. I combined them into a single reporting model, so the "
    "dashboards finally showed one version of the numbers. Your posting asks for strong SQL and Power BI "
    "skills, and this project used both every day.",
    "Reports took too long to produce, so I automated them. Using SQL and Python scripts, I cut report "
    "preparation from 6 hours to 1 hour. The time that came back went into answering follow-up questions from "
    "the stores instead of rebuilding the same tables. Before BrightMart, at Northfield Logistics, I maintained "
    "delivery performance reports in Excel and SQL and prepared data in Python with pandas for the forecasting "
    "team. That taught me to explain a number before anyone asks about it, and at Northwind I would use the "
    "same habit to coach junior analysts and keep client reporting reliable.",
    "I would be glad to talk about how this fits your grocery clients and which questions you want your next "
    "reports to answer.",
]
SOURCES = [
    ["summary", "exp-1", "exp-2"],
    ["exp-1.b1", "exp-1.b2", "exp-1.b3"],
    ["exp-1.b2", "exp-2.b1", "exp-2.b2"],
    [],
]


def reply(paragraphs: list[str], sources: list[list[str]] | None = None) -> str:
    sources = sources or SOURCES
    return json.dumps(
        {
            "paragraphs": [
                {"text": t, "source_ids": sources[i] if i < len(sources) else []}
                for i, t in enumerate(paragraphs)
            ]
        }
    )


def test_good_letter_passes_without_repair() -> None:
    assert MIN_WORDS <= words(GOOD) <= MAX_WORDS, words(GOOD)
    llm = FakeLlmClient(lambda _r: reply(GOOD))
    r = write_letter(EN_PROFILE, EN_JD, llm, "en")
    assert r.source == "llm" and r.repaired == 0 and r.flags == [] and r.warnings == []
    assert (
        r.letter.subject
        == "Application for Senior Data Analyst - Retail Insights (Ref. NA-2026-0417)"
    )
    assert r.letter.salutation == "Dear Priya Nair," and r.letter.closing == "Kind regards"
    assert r.letter.word_count == words(GOOD) and len(r.letter.paragraphs) == 4


def test_request_has_no_personal_data_and_asks_for_the_right_length() -> None:
    llm = FakeLlmClient(lambda _r: reply(GOOD))
    write_letter(EN_PROFILE, EN_JD, llm, "en", start_date="1 January 2027")
    req = llm.requests[0]
    assert (
        "at least 240 and at most 350 words" in req.system
        and "Available from: 1 January 2027" in req.user
    )
    assert "Company: Northwind Analytics Ltd" in req.user
    for secret in ("Alex Morgan", "alex.morgan@example.com", "7700"):
        assert secret not in req.user


def test_cliches_trigger_a_repair_round() -> None:
    bad = [
        "I am writing to express my interest in the role at Northwind Analytics. " + GOOD[0],
        *GOOD[1:],
    ]
    replies = iter([reply(bad), reply(GOOD)])
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_letter(EN_PROFILE, EN_JD, llm, "en")
    assert r.repaired == 1 and r.flags == []
    assert (
        "stock opening" in llm.requests[1].user and "Northwind Analytics" in r.letter.paragraphs[0]
    )


def test_stubborn_phrase_is_rewritten_sentence_by_sentence() -> None:
    sentence = "I am a passionate team player who works hard."
    bad = [GOOD[0] + " " + sentence, *GOOD[1:]]

    def handler(req: LlmRequest) -> str:
        if "rewrite single sentences" in req.system:
            return json.dumps(
                {
                    "items": [
                        {
                            "index": 0,
                            "text": "I work best with other people and I finish what I start.",
                        }
                    ]
                }
            )
        return reply(bad)

    llm = FakeLlmClient(handler)
    r = write_letter(EN_PROFILE, EN_JD, llm, "en", max_repairs=0)
    assert r.changes == [(sentence, "I work best with other people and I finish what I start.")]
    assert "passionate" not in " ".join(r.letter.paragraphs) and r.flags == []


def test_a_style_point_left_open_names_the_paragraph_and_the_sentence() -> None:
    closing = "I look forward to hearing from you."
    stubborn = [*GOOD[:3], GOOD[3] + " " + closing]

    def handler(req: LlmRequest) -> str:  # the model also gives no sentence rewrite
        return '{"items": []}' if "rewrite single sentences" in req.system else reply(stubborn)

    llm = FakeLlmClient(handler)
    r = write_letter(EN_PROFILE, EN_JD, llm, "en", max_repairs=0)
    assert [f.text for f in r.flags] == ["I look forward to hearing from you"]
    assert (
        f'Cover letter, paragraph 4: "{closing}" Replace "I look forward to hearing from you" '
        "(stock closing; end with a specific next step)." in r.warnings
    )


SHORT = [GOOD[0], GOOD[1], GOOD[3]]


def test_a_short_letter_is_lengthened_after_the_normal_repairs() -> None:
    replies = iter([reply(SHORT)] * 3 + [reply(GOOD)])
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_letter(EN_PROFILE, EN_JD, llm, "en")
    assert words(SHORT) < MIN_WORDS <= (r.letter.word_count or 0) and r.warnings == []
    assert len(llm.requests) == 4
    assert f"has only {words(SHORT)} words" in llm.requests[-1].user
    assert f"add about {300 - words(SHORT)} words" in llm.requests[-1].user


def test_a_longer_letter_with_an_invented_fact_is_not_taken() -> None:
    padded = [GOOD[0], GOOD[1], GOOD[2] + " I also run 400 deployments every month.", GOOD[3]]
    replies = iter([reply(SHORT)] * 3 + [reply(padded)] * 2)
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_letter(EN_PROFILE, EN_JD, llm, "en")
    assert r.letter.paragraphs == SHORT
    assert "leave this out, the facts do not back it: 400" in llm.requests[-1].user
    assert any("too short, write 240 to 350 words" in w for w in r.warnings)


def test_fabricated_number_stops_the_run() -> None:
    bad = [GOOD[0], GOOD[1].replace("12 store managers", "400 store managers"), *GOOD[2:]]
    with pytest.raises(VerificationError, match="400") as err:
        write_letter(EN_PROFILE, EN_JD, FakeLlmClient(lambda _r: reply(bad)), "en")
    assert "paragraph 2" in err.value.detail


def test_invented_tool_stops_the_run() -> None:
    bad = [GOOD[0], GOOD[1] + " I also set up Kubernetes clusters for the dashboards.", *GOOD[2:]]
    with pytest.raises(VerificationError, match="Kubernetes"):
        write_letter(EN_PROFILE, EN_JD, FakeLlmClient(lambda _r: reply(bad)), "en")


def test_trim_mode_leaves_out_only_the_unsupported_sentences() -> None:
    bad = [
        GOOD[0],
        GOOD[1] + " I also run 400 deployments and set up Kubernetes clusters every month.",
        *GOOD[2:],
    ]
    r = write_letter(
        EN_PROFILE, EN_JD, FakeLlmClient(lambda _r: reply(bad)), "en", on_unresolved="trim"
    )
    text = " ".join(r.letter.paragraphs)
    assert r.source == "llm" and "400" not in text and "Kubernetes" not in text
    assert r.letter.paragraphs[1] == GOOD[1]  # the rest of the paragraph stays
    assert any("left out" in w and "400" in w for w in r.warnings)


def test_trim_mode_falls_back_to_the_template_when_nothing_is_left() -> None:
    bad = ["I run 400 deployments.", "I run 900 servers."]
    r = write_letter(
        EN_PROFILE, EN_JD, FakeLlmClient(lambda _r: reply(bad)), "en", on_unresolved="trim"
    )
    assert r.source == "template" and any("template" in w for w in r.warnings)


@pytest.mark.parametrize(
    ("company", "written"),
    [
        ("DO & CO Airline Catering", "DO & CO Airline Catering"),
        ("DO & CO AG", "DO & CO"),
        ("Muster GmbH & Co. KG", "Muster"),
        ("Muster & Co. KG", "Muster"),
        ("Acme Co.", "Acme"),
    ],
)
def test_and_co_is_part_of_the_name_unless_it_is_a_legal_form(company: str, written: str) -> None:
    jd = EN_JD.model_copy(update={"company": company, "role_title": "Kitchen Help"})
    assert check_constraints([f"I am applying to {written} as Kitchen Help."], jd) == []


def test_company_and_role_must_be_named() -> None:
    assert check_constraints(GOOD, EN_JD) == []
    problems = check_constraints(["Some text about analytics."], EN_JD)
    assert len(problems) == 2
    # English letter for a German posting must NOT be forced to paste the German role title verbatim
    de_jd = EN_JD.model_copy(
        update={"language": "de", "role_title": "Experte für KI-Entwicklung (m/w/d)"}
    )
    assert (
        check_constraints(["I am applying to Northwind Analytics for the AI role."], de_jd, "en")
        == []
        and "Northwind Analytics Ltd" in problems[0]
    )
    r = write_letter(
        EN_PROFILE,
        EN_JD,
        FakeLlmClient(
            lambda _r: reply([GOOD[0].replace("Northwind Analytics", "your company"), *GOOD[1:]])
        ),
        "en",
    )
    assert any("name the company" in w for w in r.warnings)


def test_long_dashes_are_reduced_without_asking_the_model() -> None:
    dashy = [p.replace(", and ", " — and ").replace(". ", " — ", 1) for p in GOOD]
    out = fix_dashes(dashy)
    assert sum(p.count("—") for p in out) <= 2
    llm = FakeLlmClient(lambda _r: reply(dashy))
    r = write_letter(EN_PROFILE, EN_JD, llm, "en")
    assert sum(p.count("—") for p in r.letter.paragraphs) <= 2 and r.repaired == 0


def test_no_llm_gives_a_template_letter_with_a_warning() -> None:
    r = write_letter(EN_PROFILE, EN_JD, None, "en")
    assert r.source == "template" and any("No AI model" in w for w in r.warnings)
    text = " ".join(r.letter.paragraphs)
    assert "Northwind Analytics Ltd" in text and "BrightMart Ltd" in text
    de = write_letter(DE_PROFILE, DE_JD, None, "de")
    assert (
        de.letter.subject
        == "Bewerbung als Backend-Entwickler (m/w/d) Logistiksoftware (Kennziffer IW-2026-118)"
    )
    assert (
        de.letter.salutation == "Sehr geehrte Frau Brandt,"
        and de.letter.closing == "Mit freundlichen Grüßen"
    )
    assert "Isarwerk Software GmbH" in " ".join(de.letter.paragraphs)


def test_llm_failure_falls_back_to_template() -> None:
    def boom(_r: LlmRequest) -> str:
        from tailrd.errors import LlmUnavailableError

        raise LlmUnavailableError("The AI provider is down.")

    r = write_letter(EN_PROFILE, EN_JD, FakeLlmClient(boom), "en")
    assert r.source == "template" and any("down" in w for w in r.warnings)


def test_scan_flags_structure_and_german_cliches() -> None:
    flags = scan(["- first point\n- second point", "Short."], "en")
    rules = {f.rule for f in flags}
    assert {"bullets", "length"} <= rules
    de = scan_phrases(
        ["Hiermit bewerbe ich mich als hochmotivierter Teamplayer um die Stelle."], "de"
    )
    assert {f.text.lower() for f in de} >= {"hiermit bewerbe ich mich", "teamplayer"}
    clean_de = "Ich habe bei Rheinwerk die Antwortzeit einer Abfrage von 1,8 s auf 0,4 s gesenkt."
    assert scan_phrases([clean_de], "de") == []


def test_scan_catches_ai_tells_and_inflected_german_cliches() -> None:
    en = scan_phrases(
        [
            "I'm thrilled to apply. Moreover, I spearheaded a pipeline and leveraged Python. "
            "It's not just about code. I would be a valuable asset."
        ],
        "en",
    )
    found = {f.text.lower() for f in en}
    assert {"i'm thrilled", "moreover", "spearheaded", "leveraged", "valuable asset"} <= found
    de = scan_phrases(
        [
            "Als hochmotivierter, lösungsorientierter Entwickler wäre ich eine Bereicherung für Ihr Team."
        ],
        "de",
    )
    assert {"hochmotivierter", "lösungsorientierter"} <= {f.text.lower() for f in de}
    # a transition word mid-sentence is fine; only a sentence opener is flagged
    assert scan_phrases(["The report was, moreover, used weekly."], "en") == []
    assert scan_phrases(["Zudem habe ich Tests geschrieben."], "de") == []


def test_scan_flags_repetitive_rhythm_and_starts() -> None:
    flat = " ".join(["I built a report for the team today."] * 7)
    rules = {f.rule for f in scan([flat], "en")}
    assert {"rhythm", "starts"} <= rules


def test_rewrite_is_skipped_without_flags_or_client() -> None:
    ledger = build_ledger(EN_PROFILE)
    assert rewrite_flagged_sentences(GOOD, "en", FakeLlmClient(), ledger).changes == []
    assert rewrite_flagged_sentences(["I am a team player."], "en", None, ledger).changes == []


def test_scan_catches_wikipedia_ai_writing_signs_en_and_de() -> None:
    en = scan_phrases(
        [
            "This project stands as a testament to our commitment to quality, highlighting broader trends. "
            "In summary, I hope this helps and let me know if you need [placeholder]."
        ],
        "en",
    )
    en_hits = {f.text.lower() for f in en}
    assert {
        "stands as",
        "commitment to",
        "in summary",
        "i hope this helps",
        "let me know",
    } <= en_hits

    de = scan_phrases(
        [
            "Dieses Projekt spielt eine entscheidende Rolle; es unterstreicht meine Arbeit. "
            "Zusammenfassend lassen Sie mich wissen, ob [Platzhalter] passt."
        ],
        "de",
    )
    de_hits = {f.text.lower() for f in de}
    assert {
        "spielt eine entscheidende rolle",
        ";",
        "unterstreicht",
        "zusammenfassend",
        "lassen sie mich wissen",
    } <= de_hits
    # Rules with cv: false (like German semicolons or English 'robust') do not trigger in CV mode.
    assert scan_phrases(["Python; FastAPI"], "de", cv=True) == []
    assert scan_phrases(["Built robust pipelines."], "en", cv=True) == []


def test_trim_mode_finds_a_sentence_with_a_grouped_number_or_a_skill_alias() -> None:
    bad = [GOOD[0], GOOD[1] + " I also ran 60,000 jobs. We used k8s for that.", *GOOD[2:]]
    r = write_letter(
        EN_PROFILE, EN_JD, FakeLlmClient(lambda _r: reply(bad)), "en", on_unresolved="trim"
    )
    assert r.source == "llm" and r.letter.paragraphs == GOOD


COPIED = "I build and maintain dashboards in Power BI for store and regional managers."


def test_a_passage_copied_from_the_posting_is_flagged_once() -> None:
    posting = posting_phrases(EN_JD, "")
    flags = scan_copied(["I like SQL. " + COPIED], posting)
    assert [f.text for f in flags] == [
        "build and maintain dashboards in Power BI for store and regional managers"
    ]
    # The company, the job title and small words are no copy, and neither is the own CV.
    assert scan_copied(["The Senior Data Analyst role at Northwind Analytics Ltd."], posting) == []
    assert scan_copied([COPIED], posting_phrases(EN_JD, COPIED)) == []
    assert scan_copied(GOOD, posting) == []


def test_a_copied_passage_is_written_again_and_named_when_it_stays() -> None:
    bad = [GOOD[0], GOOD[1] + " " + COPIED, *GOOD[2:]]
    replies = iter([reply(bad), reply(GOOD)])
    llm = FakeLlmClient(lambda _r: next(replies))
    r = write_letter(EN_PROFILE, EN_JD, llm, "en")
    assert r.repaired == 1 and r.flags == [] and "copied from the posting" in llm.requests[1].user

    def stubborn(req: LlmRequest) -> str:
        return '{"items": []}' if "rewrite single sentences" in req.system else reply(bad)

    r = write_letter(EN_PROFILE, EN_JD, FakeLlmClient(stubborn), "en", max_repairs=0)
    assert any("copied from the posting" in w for w in r.warnings)
