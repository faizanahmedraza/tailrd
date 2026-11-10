"""Dev helper: show what the LLM returns for the experience section of the German sample CV."""

from pathlib import Path

from tailrd.config import Settings
from tailrd.llm.base import LlmRequest
from tailrd.llm.factory import create_client
from tailrd.llm.prompt_loader import load_prompt
from tailrd.profile.parser import ParsedCv
from tailrd.profile.rules import mask_contact

text = (Path(__file__).resolve().parents[1] / "tests/fixtures/cv_de.txt").read_text(
    encoding="utf-8"
)
req = LlmRequest(
    system=load_prompt("profile_parse").text,
    user=f"CV text:\n<<<\n{mask_contact(text)}\n>>>",
    task="extract",
)
parsed = create_client(Settings()).complete_json(req, ParsedCv)
for e in parsed.experience:
    print(e.company, "|", e.title, "|", e.start, "|", e.end, "|", e.current)
