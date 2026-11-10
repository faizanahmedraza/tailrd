from datetime import date
from pathlib import Path

from tailrd.gaps.detector import detect_gaps
from tailrd.gaps.service import AnswerChoice, record_answers
from tailrd.jd.extractor import extract_jd
from tailrd.profile.answers import AnswersLog
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).parent.parent.parent
TODAY = date(2026, 11, 10)


def setup(tmp_path: Path):  # type: ignore[no-untyped-def]
    store = ProfileStore(tmp_path)
    store.save(parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8")))
    jd = extract_jd((ROOT / "samples/jd_de.txt").read_text(encoding="utf-8"), None).jd
    log = AnswersLog(store.answers_path)
    gaps = detect_gaps(store.load(), jd, log.answered(), log.known_gaps(), TODAY)  # type: ignore[arg-type]
    return store, log, jd, gaps


def test_answer_skip_and_consent(tmp_path: Path) -> None:
    store, log, jd, gaps = setup(tmp_path)
    assert [g.question.key for g in gaps] == [
        "permit:work_authorization",
        "tool:kubernetes",
        "metric:exp-2",
    ]
    records = record_answers(
        log, store, gaps,
        [
            AnswerChoice("permit:work_authorization", "EU citizen", save=True),
            AnswerChoice("tool:kubernetes", skip=True),
            AnswerChoice("metric:exp-2", answer="Maintained a tool used by 30 colleagues", save=False),
            AnswerChoice("not:asked", answer="ignored"),
        ],
        job_ref=jd.job_id,
    )  # fmt: skip
    assert [r.status for r in records] == ["answered", "skipped", "answered"]
    profile = store.load()
    assert profile and profile.extras.work_authorization == "EU citizen"  # consented
    assert log.known_gaps() == {"tool:kubernetes"}
    assert log.answered()["metric:exp-2"].startswith("Maintained")
    # The unsaved answer stays in the log only, not in the profile.
    assert "30 colleagues" not in profile.model_dump_json()


def test_next_job_does_not_ask_again(tmp_path: Path) -> None:
    store, log, jd, gaps = setup(tmp_path)
    record_answers(
        log, store, gaps,
        [AnswerChoice(g.question.key, "yes, 1 year at Acme" if i == 0 else "", skip=i != 0, save=i == 0) for i, g in enumerate(gaps)],
    )  # fmt: skip
    again = detect_gaps(store.load(), jd, log.answered(only_saved=True), log.known_gaps(), TODAY)  # type: ignore[arg-type]
    assert again == []


def test_empty_answer_is_a_skip_and_unconsented_save_is_ignored(tmp_path: Path) -> None:
    store, log, _jd, gaps = setup(tmp_path)
    recs = record_answers(log, store, gaps, [AnswerChoice(gaps[0].question.key, "   ", save=True)])
    assert recs[0].status == "skipped" and not recs[0].save_to_profile


def test_language_answer_updates_profile_language(tmp_path: Path) -> None:
    store, log, _jd, _gaps = setup(tmp_path)
    from tailrd.models.gaps import Gap, Question

    gap = Gap(
        reason="ambiguous", question=Question(key="language:english", text="Level?", kind="level")
    )
    record_answers(log, store, [gap], [AnswerChoice("language:english", "C2", save=True)])
    levels = {x.language: x.level for x in store.load().languages}  # type: ignore[union-attr]
    assert levels["Englisch"] == "C2"  # existing German-named entry updated, not duplicated
