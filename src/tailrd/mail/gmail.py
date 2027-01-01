"""Read emails from Gmail over IMAP, read-only.

Mailboxes are opened with EXAMINE and messages fetched with BODY.PEEK, so nothing is marked as
read, moved or deleted. Headers are read first; only emails that look relevant (a tracked company
or an application word in the sender or subject) are downloaded, in batches and only their first
BODY_PREFIX_BYTES: the text parts come first, so big attachments (an offer letter PDF) cost nothing.
"""

from __future__ import annotations

import contextlib
import email
import imaplib
import re
import ssl
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from email import policy
from email.message import EmailMessage, MIMEPart
from email.utils import parsedate_to_datetime
from typing import Protocol

from tailrd.errors import MailError
from tailrd.jd.html_text import html_to_text
from tailrd.logging_setup import get_logger
from tailrd.mail.models import Folder, MailMessage
from tailrd.textutil import strip_invisible

log = get_logger("mail.gmail")

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
MAX_PER_FOLDER = 300  # newest messages per folder
MAX_BODIES_PER_FOLDER = 300  # body downloads per folder, so one busy folder never starves another
BODY_PREFIX_BYTES = 256_000  # enough for the text and HTML parts; attachments come after them
BODY_BATCH = 25  # bodies per FETCH round trip
HEADER_BATCH = 100
MAX_TEXT_CHARS = 20_000
HEADER_FIELDS = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_LIST_LINE = re.compile(rb'^\((?P<flags>[^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (?P<name>.+)$')
_UID = re.compile(rb"\bUID (\d+)")

Relevant = Callable[[MailMessage], bool]


class ImapConnection(Protocol):
    """The part of imaplib.IMAP4 the reader uses (a fake stands in for it in tests)."""

    def login(self, user: str, password: str) -> tuple[str, Sequence[object]]: ...
    def list(self) -> tuple[str, Sequence[object]]: ...
    def select(self, mailbox: str = ..., readonly: bool = ...) -> tuple[str, Sequence[object]]: ...
    def uid(self, command: str, *args: str) -> tuple[str, Sequence[object]]: ...
    def logout(self) -> tuple[str, Sequence[object]]: ...


Connect = Callable[[], ImapConnection]


class MailSource(Protocol):
    def fetch(
        self, folders: Sequence[Folder], since: date, relevant: Relevant
    ) -> list[MailMessage]:
        """Emails since the day in the folders; bodies only for the relevant ones."""
        ...


def imap_since(day: date) -> str:
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"


def _quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(raw: bytes) -> str:
    text = raw.decode("ascii", "replace").strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = re.sub(r"\\(.)", r"\1", text[1:-1])
    return text


def _body_fetch_spec() -> str:
    return f"(BODY.PEEK[]<0.{BODY_PREFIX_BYTES}>)"


def find_mailboxes(conn: ImapConnection) -> dict[Folder, str]:
    """Mailbox names for Primary, Updates (both in INBOX), All Mail, Spam and Trash, in any language."""
    boxes: dict[Folder, str] = {"primary": "INBOX", "updates": "INBOX"}
    typ, lines = conn.list()
    if typ != "OK":
        return boxes
    for line in lines:
        if not isinstance(line, bytes):
            continue
        m = _LIST_LINE.match(line)
        if not m:
            continue
        flags = m.group("flags").lower()
        if b"\\junk" in flags:
            boxes["spam"] = _unquote(m.group("name"))
        elif b"\\trash" in flags:
            boxes["trash"] = _unquote(m.group("name"))
        elif b"\\all" in flags:
            boxes["all_mail"] = _unquote(m.group("name"))
    return boxes


def _header_text(raw: bytes) -> EmailMessage:
    return email.message_from_bytes(raw, policy=policy.default)


def _sender(msg: EmailMessage) -> tuple[str, str]:
    try:
        header = msg["From"]
        addresses = getattr(header, "addresses", ()) if header is not None else ()
        if addresses:
            return str(addresses[0].display_name or ""), str(addresses[0].addr_spec or "")
        return str(header or ""), ""
    except (ValueError, IndexError, AttributeError):  # malformed From: keep the mail, no sender
        return "", ""


def _received(msg: EmailMessage) -> datetime | None:
    value = msg["Date"]
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(str(value))
    except (TypeError, ValueError):  # unparseable date: the mail still counts
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _clean_text(text: str) -> str:
    return strip_invisible(text).strip()


def _part_text(part: MIMEPart | None) -> str:
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, ValueError, UnicodeError, KeyError):
        return ""
    if not isinstance(content, str):
        return ""
    raw = (
        html_to_text(content, keep_hidden=True) if part.get_content_subtype() == "html" else content
    )
    return _clean_text(raw)


def body_text(raw: bytes) -> str:
    """Readable text of a full email (HTML preferred when present, falling back to plain text).

    Modern portals such as LinkedIn often put the actual employer update only in the HTML card
    while leaving a stripped URL/footer fallback in text/plain.
    """
    msg = _header_text(raw)
    html = _part_text(msg.get_body(preferencelist=("html",)))
    if len(html) >= 40:
        return html[:MAX_TEXT_CHARS]
    plain = _part_text(msg.get_body(preferencelist=("plain",)))
    chosen = plain if len(plain) > len(html) else html
    return chosen[:MAX_TEXT_CHARS]


def parse_header(raw: bytes, folder: Folder, uid: str) -> MailMessage:
    msg = _header_text(raw)
    name, address = _sender(msg)
    message_id = str(msg["Message-ID"] or "").strip().strip("<>")[:300]
    return MailMessage(
        key=message_id or f"{folder}:{uid}",
        folder=folder,
        sender_name=name[:200],
        sender_address=address[:200],
        subject=str(msg["Subject"] or "")[:300],
        received=_received(msg),
    )


def _fetched(data: Sequence[object]) -> list[tuple[bytes, bytes]]:
    """(response line, literal) pairs from an imaplib FETCH answer."""
    return [
        (item[0], item[1])
        for item in data
        if isinstance(item, tuple)
        and len(item) == 2
        and isinstance(item[0], bytes)
        and isinstance(item[1], bytes)
    ]


class GmailImapSource:
    def __init__(
        self,
        address: str,
        app_password: str,
        *,
        connect: Connect | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.address = address
        self.app_password = app_password.replace(" ", "")
        self._connect = connect or (lambda: self._ssl_connect(timeout))

    @staticmethod
    def _ssl_connect(timeout: float) -> ImapConnection:
        context = ssl.create_default_context()
        return imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=context, timeout=timeout)

    def fetch(
        self, folders: Sequence[Folder], since: date, relevant: Relevant
    ) -> list[MailMessage]:
        try:
            conn = self._connect()
        except (OSError, imaplib.IMAP4.error) as exc:
            raise MailError(
                "Could not reach Gmail. Check your internet connection and try again.",
                detail=type(exc).__name__,
            ) from exc
        try:
            try:
                conn.login(self.address, self.app_password)
            except imaplib.IMAP4.error as exc:
                raise MailError(
                    "Gmail did not accept the login. Use an app password (Google Account > "
                    "Security > 2-Step Verification > App passwords), not your normal password, "
                    "and check the address in TAILRD_GMAIL_ADDRESS.",
                    detail="IMAP LOGIN failed",
                ) from exc
            return self._read(conn, folders, since, relevant)
        except (OSError, imaplib.IMAP4.abort) as exc:
            raise MailError(
                "The connection to Gmail broke off. Try again.", detail=type(exc).__name__
            ) from exc
        except imaplib.IMAP4.error as exc:
            raise MailError(
                "Gmail refused a read-only request. Make sure IMAP is enabled in Gmail settings "
                "(Forwarding and POP/IMAP), then try again.",
                detail=type(exc).__name__,
            ) from exc
        finally:
            # Already closed means nothing is left to release.
            with contextlib.suppress(OSError, imaplib.IMAP4.error):
                conn.logout()

    def _read(
        self, conn: ImapConnection, folders: Sequence[Folder], since: date, relevant: Relevant
    ) -> list[MailMessage]:
        boxes = find_mailboxes(conn)
        found: list[MailMessage] = []
        seen_keys: set[str] = set()
        selected = ""
        for folder in folders:
            name = boxes.get(folder)
            if name is None:
                log.info("mailbox for %s not found", folder)
                continue
            if name != selected:  # Primary and Updates share INBOX: open it once
                typ, _ = conn.select(_quote(name), readonly=True)
                if typ != "OK":
                    log.info("could not open mailbox for %s", folder)
                    selected = ""
                    continue
                selected = name
            criteria = ["SINCE", imap_since(since)]
            if folder == "primary":
                criteria += ["X-GM-RAW", '"category:primary"']
            elif folder == "updates":
                criteria += ["X-GM-RAW", '"category:updates"']
            typ, data = conn.uid("SEARCH", *criteria)
            raw_uids = data[0] if typ == "OK" and data and isinstance(data[0], bytes) else b""
            uids = [u.decode() for u in raw_uids.split()][-MAX_PER_FOLDER:]
            # Newest first; an email already read in an earlier folder (All Mail) is skipped.
            fresh: list[tuple[str, MailMessage]] = []
            for uid, message in reversed(self._headers(conn, folder, uids)):
                if message.key in seen_keys:
                    continue
                seen_keys.add(message.key)
                fresh.append((uid, message))
            wanted = [uid for uid, message in fresh if relevant(message)][:MAX_BODIES_PER_FOLDER]
            bodies = self._bodies(conn, wanted)
            for uid, message in fresh:
                body = bodies.get(uid)
                found.append(message.model_copy(update={"body": body}) if body else message)
            log.info("read %d headers (%d bodies) from %s", len(fresh), len(bodies), folder)
        return found

    def _headers(
        self, conn: ImapConnection, folder: Folder, uids: list[str]
    ) -> list[tuple[str, MailMessage]]:
        out: list[tuple[str, MailMessage]] = []
        for start in range(0, len(uids), HEADER_BATCH):
            chunk = ",".join(uids[start : start + HEADER_BATCH])
            typ, data = conn.uid("FETCH", chunk, HEADER_FIELDS)
            if typ != "OK":
                continue
            for line, literal in _fetched(data):
                uid_match = _UID.search(line)
                if uid_match:
                    uid = uid_match.group(1).decode()
                    out.append((uid, parse_header(literal, folder, uid)))
        out.sort(key=lambda item: int(item[0]))  # servers may answer out of order
        return out

    def _bodies(self, conn: ImapConnection, uids: list[str]) -> dict[str, str]:
        """Text of the given emails, fetched in batches (one round trip per BODY_BATCH)."""
        out: dict[str, str] = {}
        for start in range(0, len(uids), BODY_BATCH):
            typ, data = conn.uid(
                "FETCH", ",".join(uids[start : start + BODY_BATCH]), _body_fetch_spec()
            )
            if typ != "OK":
                continue
            for line, literal in _fetched(data):
                uid_match = _UID.search(line)
                if uid_match:
                    out[uid_match.group(1).decode()] = body_text(literal)
        return out
