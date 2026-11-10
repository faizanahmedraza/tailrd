"""Dev helper: try several Gemini model names once each (no retries) and report status."""

import sys

from tailrd.config import Settings
from tailrd.errors import TailrdError
from tailrd.llm.base import LlmRequest
from tailrd.llm.gemini import GeminiClient
from tailrd.llm.http import build_client

s = Settings()
for model in sys.argv[1:]:
    client = GeminiClient(
        api_key=s.api_key(),
        extract_model=model,
        write_model=model,
        http=build_client(60, s.http_proxy),
        max_attempts=1,
    )
    try:
        out = client.complete_text(
            LlmRequest("Answer briefly.", "Say: Grüße aus München", temperature=0)
        )
        print(f"{model}: OK -> {out[:60]!r}")
    except TailrdError as exc:
        print(f"{model}: FAIL -> {exc.detail[:120]!r}")
