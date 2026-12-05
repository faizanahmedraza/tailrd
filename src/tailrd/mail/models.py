"""Mail check models: a message read from Gmail and a proposed tracker update."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from tailrd.models.application import Status
from tailrd.models.base import TailrdModel

Folder = Literal["primary", "updates", "all_mail", "spam", "trash"]
FOLDERS: tuple[Folder, ...] = ("primary", "updates", "all_mail", "spam", "trash")
FOLDER_LABELS: dict[str, str] = {
    "primary": "Primary",
    "updates": "Updates",
    "all_mail": "All Mail",
    "spam": "Spam",
    "trash": "Trash",
}
MailKind = Literal["receipt", "interview", "offer", "rejection"]
KIND_LABELS: dict[str, str] = {
    "receipt": "Application received",
    "interview": "Interview invitation",
    "offer": "Offer",
    "rejection": "Rejection",
}
KIND_STATUS: dict[str, Status] = {
    "receipt": "applied",
    "interview": "interview",
    "offer": "offer",
    "rejection": "rejected",
}


class MailMessage(TailrdModel):
    """One email, reduced to what the check needs. The body never leaves this computer."""

    key: str  # Message-ID, or folder and UID when the mail has none
    folder: Folder
    sender_name: str = ""
    sender_address: str = ""
    subject: str = ""
    received: datetime | None = None
    body: str = ""

    @property
    def sender_domain(self) -> str:
        return self.sender_address.rpartition("@")[2].casefold()


class Classification(TailrdModel):
    kind: MailKind
    evidence: str  # the phrase that decided it, shown to the user


class Proposal(TailrdModel):
    """A suggested status change for one application, waiting for the user's decision."""

    key: str
    folder: Folder
    received: datetime | None = None
    sender: str = ""
    subject: str = ""
    kind: MailKind
    evidence: str = ""
    app_id: int
    company: str = ""
    role: str = ""
    also_ids: list[int] = Field(default_factory=list)  # other applications the mail could be about
    current_status: Status
    proposed_status: Status

    @property
    def folder_label(self) -> str:
        return FOLDER_LABELS[self.folder]

    @property
    def kind_label(self) -> str:
        return KIND_LABELS[self.kind]

    @property
    def misfiled(self) -> bool:
        """Good news that landed in Spam or Trash is easy to miss."""
        return self.folder in ("spam", "trash") and self.kind in ("interview", "offer")
