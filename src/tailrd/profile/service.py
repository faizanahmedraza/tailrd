"""Profile use cases shared by the API and the CLI."""

from __future__ import annotations

from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.llm.base import LlmClient
from tailrd.models.profile import Profile
from tailrd.profile.diff import Change, diff_profiles
from tailrd.profile.extract_text import extract_text, normalize_text
from tailrd.profile.parser import ParseResult, parse_profile
from tailrd.profile.store import ProfileStore


class ProfileService:
    def __init__(self, store: ProfileStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings

    def parse_upload(
        self,
        data: bytes,
        filename: str,
        llm: LlmClient | None,
        *,
        ocr: bool = False,
        extra_text: str = "",
        keep_source: bool = True,
    ) -> ParseResult:
        """Read a CV file and keep the raw upload (unless `keep_source` is off). Nothing is saved to the profile yet."""
        text = extract_text(data, filename, max_bytes=self.settings.max_cv_upload_bytes, ocr=ocr)
        if extra_text.strip():
            text = f"{text}\n\n{normalize_text(extra_text)}"
        if keep_source:
            self.store.save_source(data, filename)
        return parse_profile(text, llm)

    def parse_pasted(
        self, text: str, llm: LlmClient | None, *, keep_source: bool = True
    ) -> ParseResult:
        cleaned = normalize_text(text)
        if len(cleaned) < 40:
            raise ProfileValidationError("The pasted text is too short to be a CV.")
        if keep_source:
            self.store.save_source(cleaned.encode("utf-8"), "pasted-cv.txt")
        return parse_profile(cleaned, llm)

    def propose(self, new: Profile) -> list[Change]:
        return diff_profiles(self.store.load(), new)

    def commit(self, new: Profile, *, confirm: bool) -> list[Change]:
        """Save the profile. Overwriting an existing profile needs confirm=True."""
        existing = self.store.load()
        changes = diff_profiles(existing, new)
        if existing is not None and changes and not confirm:
            raise ProfileValidationError(
                f"{len(changes)} changes need your confirmation before the profile is overwritten."
            )
        if existing is None or changes:
            self.store.save(new)
        return changes
