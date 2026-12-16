"""E-mail logging over IMAP (AM-09).

Every 5 minutes each active mailbox with logging switched on is read over IMAP with TLS
(certificate verified). New messages since the last seen UID are matched against contacts by
the From, To and Cc addresses; a message with a known contact is stored once (by Message-ID)
as an `email` interaction on that contact's account. Messages without a known contact are
skipped, so personal mail is not copied (C3 data privacy). The password is read from the
environment variable named in `secret_ref` and never stored in the database (NFR-02).
"""

import contextlib
import email
import email.policy
import imaplib
import logging
import os
import re
import ssl
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from typing import Any, Protocol

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.models.accounts import Contact, Interaction
from app.models.mail import Mailbox
from app.services import contact_service, mail_errors, notification_service

log = logging.getLogger(__name__)

MAX_PER_POLL = 200
BODY_CHARS = 8000
_ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,99}$")
MAILBOX_FIELDS = (
    "email",
    "imap_host",
    "imap_port",
    "smtp_host",
    "smtp_port",
    "username",
    "secret_ref",
    "folders",
    "daily_limit",
    "is_active",
    "log_emails",
    "purpose",
    "use_for_outreach",
)


class ImapClient(Protocol):
    def login(self, user: str, password: str) -> Any: ...
    def select(self, mailbox: str = ..., readonly: bool = ...) -> Any: ...
    def uid(self, command: str, *args: Any) -> Any: ...
    def response(self, code: str) -> Any: ...
    def logout(self) -> Any: ...


def _connect_default(host: str, port: int) -> ImapClient:
    return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=30)


# Replaced in tests with a fake server.
connect: Callable[[str, int], ImapClient] = _connect_default


# ------------------------------------------------------------------ CRUD (Admin)
def get_mailbox(db: Session, mailbox_id: uuid.UUID) -> Mailbox:
    box = db.get(Mailbox, mailbox_id)
    if box is None:
        raise NotFound("Mailbox not found")
    return box


def _validate(data: dict[str, Any]) -> None:
    ref = data.get("secret_ref")
    if ref is not None and not _ENV_RE.match(ref):
        raise AppError(
            "Secret reference must be an environment variable name such as "
            "MAILBOX_INFO_PASSWORD (capital letters, digits, underscores)",
            code="validation_error",
        )
    folders = data.get("folders")
    if folders is not None and not [f for f in folders if f.strip()]:
        raise AppError("Give at least one folder", code="validation_error")


def create_mailbox(db: Session, data: dict[str, Any]) -> Mailbox:
    _validate(data)
    address = data["email"].strip().lower()
    if db.scalar(select(Mailbox.id).where(func.lower(Mailbox.email) == address)):
        raise Conflict("This mailbox is already connected")
    box = Mailbox(**{k: v for k, v in data.items() if k in MAILBOX_FIELDS})
    box.email = address
    box.username = data.get("username") or address
    db.add(box)
    db.commit()
    return box


def update_mailbox(db: Session, box: Mailbox, changes: dict[str, Any]) -> Mailbox:
    _validate(changes)
    for key in MAILBOX_FIELDS:
        if key in changes and changes[key] is not None and key != "email":
            setattr(box, key, changes[key])
    db.commit()
    return box


def has_password(box: Mailbox) -> bool:
    return bool(os.environ.get(box.secret_ref))


# ------------------------------------------------------------------ matching
def addresses(msg: EmailMessage, *headers: str) -> list[str]:
    values = [str(v) for h in headers for v in (msg.get_all(h) or [])]
    return [a.strip().lower() for _, a in getaddresses(values) if a and "@" in a]


def contacts_by_email(db: Session, emails: Iterable[str]) -> dict[str, Contact]:
    wanted = list({e for e in emails if e})
    if not wanted:
        return {}
    rows = db.scalars(
        select(Contact).where(
            Contact.email.in_(wanted),
            Contact.deleted_at.is_(None),
            Contact.account_id.is_not(None),
        )
    )
    return {c.email: c for c in rows if c.email}


def _text_body(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, ValueError):
        return ""
    if part.get_content_type() == "text/html":
        content = re.sub(r"<[^>]+>", " ", content)
    return re.sub(r"[ \t]+", " ", str(content)).strip()[:BODY_CHARS]


def log_message(db: Session, box: Mailbox, raw: bytes) -> list[Interaction]:
    """Store one message on the timeline of every account with a matching contact."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(msg, EmailMessage)
    message_id = (msg.get("Message-ID") or "").strip()[:500] or None
    sender = addresses(msg, "From")
    recipients = addresses(msg, "To", "Cc")
    outbound = box.email.lower() in sender
    known = contacts_by_email(db, recipients if outbound else sender + recipients)
    known.pop(box.email.lower(), None)
    if not known:
        return []
    try:
        occurred = parsedate_to_datetime(str(msg.get("Date"))) if msg.get("Date") else utcnow()
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        occurred = utcnow()
    subject = str(msg.get("Subject") or "")[:500]
    body = _text_body(msg)
    created: list[Interaction] = []
    done_accounts: set[uuid.UUID] = set()
    # One interaction per account; the first matching contact on it is linked.
    ordered = [known[a] for a in (sender + recipients) if a in known]
    for contact in ordered:
        assert contact.account_id is not None
        if contact.account_id in done_accounts:
            continue
        done_accounts.add(contact.account_id)
        if message_id and db.scalar(
            select(Interaction.id).where(
                Interaction.external_message_id == message_id,
                Interaction.account_id == contact.account_id,
            )
        ):
            continue
        created.append(
            contact_service.log_interaction(
                db,
                account_id=contact.account_id,
                type_="email",
                occurred_at=occurred,
                subject=subject or "(no subject)",
                body=body,
                direction="out" if outbound else "in",
                contact_id=contact.id,
                external_message_id=message_id,
                mailbox_id=box.id,
                commit=False,
            )
        )
    db.commit()
    return created


# ------------------------------------------------------------------ polling
def _ok(result: Any, what: str) -> list[Any]:
    status, data = result
    if status != "OK":
        if what == "login":
            raise AppError(
                "Login failed: the username or password is wrong. Use the full e-mail address "
                f"as the username and check the password in .env. (IMAP said: {data!r})"[:2000],
                code="imap_error",
            )
        raise AppError(f"IMAP {what} failed: {data!r}", code="imap_error")
    return list(data or [])


def failure_message(box: Mailbox, exc: BaseException) -> str:
    """What the Admin sees in "Last error" (ENG-02): what is wrong and what to check."""
    if isinstance(exc, AppError):
        return exc.message[:2000]
    return mail_errors.describe(exc, "IMAP", box.imap_host, box.imap_port)[:2000]


def test_connection(db: Session, box: Mailbox) -> str:
    """Log in and open each folder read-only, without reading any message (ENG-02).
    Returns a short summary; raises AppError with a clear message and saves it as last_error."""
    password = os.environ.get(box.secret_ref)
    try:
        if not password:
            raise AppError(
                f"Environment variable {box.secret_ref} is not set on the server", code="no_secret"
            )
        if not box.imap_host:
            raise AppError("The mailbox has no IMAP host", code="validation_error")
        client = connect(box.imap_host, box.imap_port)
        try:
            _ok(client.login(box.username, password), "login")
            counts = []
            for folder in box.folders or ["INBOX"]:
                data = _ok(client.select(folder, readonly=True), f"select {folder}")
                counts.append(f"{folder}: {int(data[0]) if data and data[0] else 0} messages")
        finally:
            with contextlib.suppress(Exception):
                client.logout()
    except Exception as exc:
        db.rollback()
        box.last_error = failure_message(box, exc)
        db.commit()
        raise AppError(box.last_error, code="mailbox_error", status_code=502) from exc
    box.last_error = None
    db.commit()
    return f"Logged in to {box.imap_host} as {box.username}. " + "; ".join(counts)


def poll_mailbox(db: Session, box: Mailbox) -> tuple[int, int]:
    """Read new messages from each folder; returns (messages read, interactions logged)."""
    password = os.environ.get(box.secret_ref)
    if not password:
        raise AppError(f"Environment variable {box.secret_ref} is not set", code="no_secret")
    if not box.imap_host:
        raise AppError("The mailbox has no IMAP host", code="validation_error")
    client = connect(box.imap_host, box.imap_port)
    read = logged = 0
    state = dict(box.state or {})
    try:
        _ok(client.login(box.username, password), "login")
        for folder in box.folders or ["INBOX"]:
            _ok(client.select(folder, readonly=True), f"select {folder}")
            validity = _uidvalidity(client)
            fstate = state.get(folder) or {}
            if fstate.get("uidvalidity") != validity:
                fstate = {"uidvalidity": validity, "last_uid": 0}
            last = int(fstate.get("last_uid", 0))
            if last == 0:
                # First run: start from now; old mail is not imported in bulk.
                uids = _ok(client.uid("search", None, "ALL"), "search")
                all_uids = [int(u) for u in b" ".join(uids).split()] if uids else []
                fstate["last_uid"] = max(all_uids, default=0)
                state[folder] = fstate
                continue
            data = _ok(client.uid("search", None, f"UID {last + 1}:*"), "search")
            uids = sorted(int(u) for u in b" ".join(data).split() if int(u) > last)
            for uid in uids[:MAX_PER_POLL]:
                fetched = _ok(client.uid("fetch", str(uid), "(BODY.PEEK[])"), "fetch")
                raw = next((p[1] for p in fetched if isinstance(p, tuple) and len(p) > 1), None)
                if raw:
                    read += 1
                    if box.log_emails:
                        logged += len(log_message(db, box, raw))
                    if box.purpose == "inquiries":
                        _inquiry_from(db, box, raw)
                    if box.use_for_outreach:
                        _outreach_from(db, box, raw)
                fstate["last_uid"] = uid
            state[folder] = fstate
    finally:
        # Closing a broken connection must not hide the real error.
        with contextlib.suppress(Exception):
            client.logout()
    box.state = state
    box.last_polled_at = utcnow()
    box.last_error = None
    db.commit()
    return read, logged


def _inquiry_from(db: Session, box: Mailbox, raw: bytes) -> None:
    """info@ mailbox (AA-01): a bad message must not stop the poll."""
    from app.services import inquiry_service

    try:
        inquiry_service.from_email(db, box, raw)
    except AppError as exc:
        db.rollback()
        log.warning(
            "inquiry_from_email_failed", extra={"mailbox": str(box.id), "error": exc.message}
        )


def _outreach_from(db: Session, box: Mailbox, raw: bytes) -> None:
    """Outreach mailbox (PL-05): replies and bounces stop sequences."""
    from app.services import outreach_replies

    try:
        outreach_replies.handle_inbound(db, box, raw)
    except AppError as exc:
        db.rollback()
        log.warning("outreach_reply_failed", extra={"mailbox": str(box.id), "error": exc.message})


def _uidvalidity(client: ImapClient) -> int | None:
    try:
        _, data = client.response("UIDVALIDITY")
        return int(data[0]) if data and data[0] else None
    except (TypeError, ValueError, IndexError):
        return None


def poll_all(db: Session) -> tuple[int, int]:
    boxes = list(
        db.scalars(
            select(Mailbox).where(
                Mailbox.is_active.is_(True),
                or_(
                    Mailbox.log_emails.is_(True),
                    Mailbox.purpose == "inquiries",
                    Mailbox.use_for_outreach.is_(True),
                ),
                # A send-only outreach mailbox (no IMAP host) is not polled.
                Mailbox.imap_host.is_not(None),
            )
        )
    )
    read = logged = 0
    for box in boxes:
        try:
            r, n = poll_mailbox(db, box)
            read, logged = read + r, logged + n
        except Exception as exc:  # one broken mailbox must not stop the others
            db.rollback()
            message = failure_message(box, exc)
            first_failure = box.last_error is None
            box.last_error = message
            box.last_polled_at = utcnow()
            db.commit()
            log.warning("mailbox_poll_failed", extra={"mailbox": str(box.id)})
            if first_failure:
                notification_service.notify_admins(
                    db,
                    event_type="mailbox_error",
                    title=f"Mailbox logging failed: {box.email}",
                    body=message,
                    link="/admin/mailboxes",
                    dedupe_key=f"mailbox_error:{box.id}:{datetime.now(UTC).date()}",
                )
    return read, logged
