"""Dev helper: one tiny live call per model role to check key, proxy and model names."""

from pydantic import BaseModel

from tailrd.config import Settings
from tailrd.errors import TailrdError
from tailrd.llm.base import LlmRequest
from tailrd.llm.factory import create_client


class Ping(BaseModel):
    ok: bool
    word: str


s = Settings()
client = create_client(s)
print(f"provider={s.llm_provider} extract={s.extract_model} write={s.write_model}")
for task in ("extract", "write"):
    req = LlmRequest(
        system="You answer with JSON only.",
        user='Return {"ok": true, "word": "Grüße"}.',
        task=task,  # type: ignore[arg-type]
        temperature=0,
    )
    try:
        print(task, "->", client.complete_json(req, Ping))
    except TailrdError as exc:
        print(task, "FAILED:", exc.user_message, "|", exc.detail[:200])
