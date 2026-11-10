"""Error taxonomy. Every error carries a plain-language message for the user."""

from __future__ import annotations


class TailrdError(Exception):
    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.detail = detail


class ConfigError(TailrdError):
    pass


class UnsupportedFileError(TailrdError):
    pass


class UnparseableDocumentError(TailrdError):
    pass


class ProfileValidationError(TailrdError):
    pass


class JdFetchError(TailrdError):
    pass


class JdIncompleteError(TailrdError):
    pass


class LlmUnavailableError(TailrdError):
    pass


class LlmSchemaError(TailrdError):
    pass


class PrivacyViolationError(TailrdError):
    pass


class VerificationError(TailrdError):
    pass


class LayoutFitError(TailrdError):
    pass


class RenderError(TailrdError):
    pass


class OutputPathError(TailrdError):
    pass
