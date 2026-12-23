"""Typed settings from environment and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from tailrd.errors import ConfigError
from tailrd.llm.ollama import is_loopback
from tailrd.profile.registry import ProfileRegistry

AppEnv = Literal["dev", "prod"]
Provider = Literal["gemini", "openai", "anthropic", "ollama", "fake"]

DEFAULT_WRITE_MODELS: dict[str, str] = {
    "gemini": "gemini-3.5-flash",
    "openai": "gpt-4.1",
    "anthropic": "claude-sonnet-5-6",
    "ollama": "qwen3:14b",
    "fake": "fake",
}
DEFAULT_EXTRACT_MODELS: dict[str, str] = {
    "gemini": "gemini-3.1-flash-lite",
    "openai": "gpt-4.1-mini",
    "anthropic": "claude-haiku-5-5",
    "ollama": "qwen3:14b",
    "fake": "fake",
}
LOCAL_PROVIDERS: frozenset[str] = frozenset({"ollama", "fake"})
WEB_SEARCH_PROVIDERS: frozenset[str] = frozenset({"gemini", "openai", "anthropic"})
DEFAULT_LLM_TIMEOUT_S = 120.0
DEFAULT_OLLAMA_TIMEOUT_S = 300.0


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", populate_by_name=True
    )

    app_env: AppEnv = Field("prod", validation_alias="TAILRD_ENV")

    @field_validator("app_env", mode="before")
    @classmethod
    def _normalize_app_env(cls, value: object) -> object:
        if isinstance(value, str):
            norm = value.strip().lower()
            aliases = {"development": "dev", "production": "prod"}
            return aliases.get(norm, norm)
        return value

    llm_provider: Provider = Field("ollama", validation_alias="TAILRD_LLM_PROVIDER")
    llm_write_model: str = Field("", validation_alias="TAILRD_LLM_WRITE_MODEL")
    llm_extract_model: str = Field("", validation_alias="TAILRD_LLM_EXTRACT_MODEL")
    llm_base_url: str = Field("", validation_alias="TAILRD_LLM_BASE_URL")
    llm_timeout_s: float | None = Field(None, validation_alias="TAILRD_LLM_TIMEOUT_S")
    ollama_num_ctx: int = Field(8192, validation_alias="TAILRD_OLLAMA_NUM_CTX")
    # Run engine: "auto" uses LangGraph when tailrd[graph] is installed, else the classic loop.
    engine: Literal["auto", "classic", "graph"] = Field("auto", validation_alias="TAILRD_ENGINE")
    # Review panel (second opinions, never scored): the default for the per-run choice.
    review_panel: bool = Field(False, validation_alias="TAILRD_REVIEW_PANEL")
    # "auto" uses CrewAI when tailrd[crew] is installed, else one direct model call per critic.
    review_engine: Literal["auto", "direct", "crew"] = Field(
        "auto", validation_alias="TAILRD_REVIEW_ENGINE"
    )
    # Who writes the text when Tailrd runs over MCP: the model above, or the connected agent itself.
    mcp_writer: Literal["tailrd", "agent"] = Field("tailrd", validation_alias="TAILRD_MCP_WRITER")
    # RAG: keyword search always; Ollama embeddings added when available ("off" = keywords only).
    rag_embedder: Literal["auto", "off"] = Field("auto", validation_alias="TAILRD_RAG_EMBEDDER")
    rag_embed_model: str = Field("bge-m3", validation_alias="TAILRD_RAG_EMBED_MODEL")
    # Facts sent per request, in characters. 0 = automatic: sized to the Ollama context window,
    # no limit for remote providers. A positive value always applies.
    rag_budget_chars: int = Field(0, ge=0, validation_alias="TAILRD_RAG_BUDGET_CHARS")
    llm_max_attempts: int = Field(4, validation_alias="TAILRD_LLM_MAX_ATTEMPTS")

    @field_validator("llm_timeout_s", mode="before")
    @classmethod
    def _empty_timeout_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    http_proxy: str = Field(
        "", validation_alias=AliasChoices("TAILRD_HTTP_PROXY", "HTTPS_PROXY", "https_proxy")
    )

    gemini_api_key: SecretStr = Field(
        SecretStr(""), validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    openai_api_key: SecretStr = Field(SecretStr(""), validation_alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr = Field(SecretStr(""), validation_alias="ANTHROPIC_API_KEY")

    @model_validator(mode="after")
    def _auto_select_provider_from_creds(self) -> Settings:
        if "llm_provider" not in self.model_fields_set:
            if self.gemini_api_key.get_secret_value():
                self.llm_provider = "gemini"
            elif self.openai_api_key.get_secret_value():
                self.llm_provider = "openai"
            elif self.anthropic_api_key.get_secret_value():
                self.llm_provider = "anthropic"
        return self

    data_dir: Path = Field(Path("data"), validation_alias="TAILRD_DATA_DIR")
    output_dir: Path = Field(Path("output"), validation_alias="TAILRD_OUTPUT_DIR")
    link_dir: str = Field("", validation_alias="TAILRD_LINK_DIR")
    extra_docs_dir: str = Field("", validation_alias="TAILRD_EXTRA_DOCS_DIR")
    log_level: str = Field("INFO", validation_alias="TAILRD_LOG_LEVEL")

    doc_font: str = Field("Source Sans 3", validation_alias="TAILRD_DOC_FONT")
    doc_line_spacing: float = Field(1.3, validation_alias="TAILRD_DOC_LINE_SPACING")
    doc_font_size: float = Field(0.0, validation_alias="TAILRD_DOC_FONT_SIZE")  # 0: layout default
    cv_mode: Literal["tailored", "strict"] = Field("tailored", validation_alias="TAILRD_CV_MODE")
    default_layout: str = Field("auto", validation_alias="TAILRD_DEFAULT_LAYOUT")
    default_letter_layout: str = Field("auto", validation_alias="TAILRD_DEFAULT_LETTER_LAYOUT")
    job_search_enabled: bool = Field(False, validation_alias="TAILRD_JOB_SEARCH_ENABLED")

    # Gmail check (read-only IMAP with an app password): replies from employers -> tracker.
    gmail_address: str = Field("", validation_alias="TAILRD_GMAIL_ADDRESS")
    gmail_app_password: SecretStr = Field(
        SecretStr(""), validation_alias="TAILRD_GMAIL_APP_PASSWORD"
    )
    # Accounts of further profiles after a complete switch: id:address:app-password, comma-separated.
    gmail_accounts: SecretStr = Field(SecretStr(""), validation_alias="TAILRD_GMAIL_ACCOUNTS")
    mail_scan_days: int = Field(10, ge=1, le=365, validation_alias="TAILRD_MAIL_SCAN_DAYS")
    mail_folders: str = Field("primary,updates,spam,trash", validation_alias="TAILRD_MAIL_FOLDERS")

    @field_validator("mail_folders")
    @classmethod
    def _check_mail_folders(cls, value: str) -> str:
        order = ("primary", "updates", "spam", "trash", "all_mail")
        chosen = [f.strip().lower() for f in value.split(",") if f.strip()]
        bad = [f for f in chosen if f not in order]
        if bad or not chosen:
            raise ValueError(
                "TAILRD_MAIL_FOLDERS takes primary, updates, spam, trash and/or all_mail, comma-separated"
            )
        wanted = set(chosen)
        return ",".join(f for f in order if f in wanted)

    max_cv_upload_bytes: int = 10 * 1024 * 1024
    max_photo_upload_bytes: int = 5 * 1024 * 1024
    max_signature_upload_bytes: int = 2 * 1024 * 1024

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    @property
    def write_model(self) -> str:
        return self.llm_write_model or DEFAULT_WRITE_MODELS[self.llm_provider]

    @property
    def extract_model(self) -> str:
        return self.llm_extract_model or DEFAULT_EXTRACT_MODELS[self.llm_provider]

    @property
    def effective_llm_timeout_s(self) -> float:
        if self.llm_timeout_s is not None:
            return self.llm_timeout_s
        return DEFAULT_OLLAMA_TIMEOUT_S if self.llm_provider == "ollama" else DEFAULT_LLM_TIMEOUT_S

    @property
    def is_local_provider(self) -> bool:
        if self.llm_provider == "ollama":
            return is_loopback(self.llm_base_url)
        return self.llm_provider in LOCAL_PROVIDERS

    @property
    def supports_web_search(self) -> bool:
        return self.llm_provider in WEB_SEARCH_PROVIDERS

    @property
    def gmail_configured(self) -> bool:
        return all(self.gmail_account)

    @property
    def own_gmail_accounts(self) -> dict[str, tuple[str, str]]:
        """Address and app password of each profile that has its own account."""
        rows = (r.split(":", 2) for r in self.gmail_accounts.get_secret_value().split(","))
        return {r[0].strip(): (r[1].strip(), r[2].strip()) for r in rows if len(r) == 3}

    @property
    def gmail_account(self) -> tuple[str, str]:
        """Address and app password of the active profile. A profile that keeps its own things and
        has no account gets none, never another profile's."""
        return self.gmail_account_of(ProfileRegistry(self.data_dir).own_id)

    def gmail_account_of(self, own_id: str) -> tuple[str, str]:
        """The account of a profile that keeps its own things; empty id: the main account."""
        if own_id:
            return self.own_gmail_accounts.get(own_id, ("", ""))
        return self.gmail_address.strip(), self.gmail_app_password.get_secret_value()

    @property
    def effective_output_dir(self) -> Path:
        """Active output folder: TAILRD_LINK_DIR when set, otherwise TAILRD_OUTPUT_DIR."""
        raw = self.link_dir.strip()
        return Path(raw).expanduser() if raw else self.output_dir

    @property
    def profile_output_dir(self) -> Path:
        """Where the active profile's job folders go (see ProfileRegistry.output_sub)."""
        return self.effective_output_dir / ProfileRegistry(self.data_dir).output_sub()

    @property
    def effective_extra_docs_dir(self) -> Path | None:
        """Optional folder containing user's extra application documents (transcripts, certificates...)."""
        raw = self.extra_docs_dir.strip()
        return Path(raw).expanduser() if raw else None

    @property
    def profile_dir(self) -> Path:
        """Folder of the active profile (data/profile unless the user switched to another one)."""
        return ProfileRegistry(self.data_dir).active_dir()

    def api_key(self) -> str:
        """Return the key for the active provider; raise only when an LLM call needs it."""
        keys = {
            "gemini": ("GEMINI_API_KEY", self.gemini_api_key),
            "openai": ("OPENAI_API_KEY", self.openai_api_key),
            "anthropic": ("ANTHROPIC_API_KEY", self.anthropic_api_key),
        }
        if self.llm_provider not in keys:
            return ""
        name, secret = keys[self.llm_provider]
        value = secret.get_secret_value()
        if not value:
            raise ConfigError(
                f"No API key for provider '{self.llm_provider}'. "
                f"Set {name} in your .env file, or choose another provider."
            )
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
