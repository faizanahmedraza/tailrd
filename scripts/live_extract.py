"""Dev helper: run the real LLM on a sample CV and the sample JDs. Prints a summary, never the key."""

from pathlib import Path

from tailrd.config import Settings
from tailrd.errors import TailrdError
from tailrd.jd.extractor import extract_jd
from tailrd.llm.factory import create_client
from tailrd.profile.parser import parse_profile

root = Path(__file__).resolve().parents[1]
client = create_client(Settings())
try:
    cv = parse_profile((root / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"), client)
    p = cv.profile
    print("CV source:", cv.source, "| warnings:", cv.warnings)
    print(
        " name:", p.contact.full_name, "| exp:", [(e.company, e.start.year) for e in p.experience]
    )
    print(
        " skills:",
        [s.name for s in p.skills],
        "| langs:",
        [(x.language, x.level) for x in p.languages],
    )
    for name in ("jd_de.txt", "jd_en.txt"):
        r = extract_jd((root / "samples" / name).read_text(encoding="utf-8"), client)
        jd = r.jd
        print(name, "source:", r.source, "| missing:", r.missing, "| warnings:", r.warnings)
        print(
            " ", jd.company, "|", jd.role_title, "|", jd.job_id, "|", jd.seniority, "|", jd.language
        )
        print("  must:", [(x.text, x.kind) for x in jd.must_have])
        print("  nice:", [(x.text, x.kind) for x in jd.nice_to_have])
        print("  keywords:", jd.keywords, "| contact:", jd.contact_person)
except TailrdError as exc:
    print("FAILED:", exc.user_message, "|", exc.detail[:300])
