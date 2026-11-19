"""Build the configured LLM client."""

from __future__ import annotations

from tailrd.config import Settings
from tailrd.errors import ConfigError
from tailrd.llm.anthropic import AnthropicClient
from tailrd.llm.base import LlmClient
from tailrd.llm.fake import FakeLlmClient
from tailrd.llm.gemini import GeminiClient
from tailrd.llm.http import build_client
from tailrd.llm.ollama import OllamaClient
from tailrd.llm.openai_compat import OpenAICompatClient


def try_create_client(settings: Settings) -> tuple[LlmClient | None, str]:
    """The configured client, or (None, reason) when AI is off or not usable."""
    if settings.llm_provider == "fake":
        return None, ""
    try:
        return create_client(settings), ""
    except ConfigError as exc:
        return None, exc.user_message


def create_client(settings: Settings) -> LlmClient:
    extract, write = settings.extract_model, settings.write_model
    base, attempts = settings.llm_base_url, settings.llm_max_attempts
    match settings.llm_provider:
        case "gemini":
            return GeminiClient(
                api_key=settings.api_key(),
                extract_model=extract,
                write_model=write,
                base_url=base,
                http=build_client(settings.llm_timeout_s, settings.http_proxy),
                max_attempts=attempts,
            )
        case "openai":
            return OpenAICompatClient(
                api_key=settings.api_key(),
                extract_model=extract,
                write_model=write,
                base_url=base,
                http=build_client(settings.llm_timeout_s, settings.http_proxy),
                max_attempts=attempts,
            )
        case "anthropic":
            return AnthropicClient(
                api_key=settings.api_key(),
                extract_model=extract,
                write_model=write,
                base_url=base,
                http=build_client(settings.llm_timeout_s, settings.http_proxy),
                max_attempts=attempts,
            )
        case "ollama":
            return OllamaClient(
                extract_model=extract,
                write_model=write,
                base_url=base,
                timeout_s=settings.llm_timeout_s,
                num_ctx=settings.ollama_num_ctx,
                max_attempts=attempts,
            )
        case _:
            return FakeLlmClient()
