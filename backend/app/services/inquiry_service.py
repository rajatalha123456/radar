"""Inbound inquiries (AA-01) and their routing to an architect (AA-03).

Every inquiry, from the website form, the info@ mailbox or entered by hand, creates or links an
account, a contact and an opportunity at stage Lead, is assigned to an architect, and queues
the research brief (AA-02, brief_service). Nothing is sent to the client automatically (C6):
the architect gets a reply draft with their booking link or a request to propose times.
"""

import email
import email.policy
import hashlib
import re
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, NotFound
from app.models.accounts import OPEN_STAGES, Account, Contact, Opportunity
from app.models.assist import INQUIRY_CHANNELS, INQUIRY_STATUSES, Inquiry
from app.models.core import User
from app.models.mail import Mailbox
from app.services import (
    account_service,
    contact_service,
    notification_service,
    pipeline_service,
    sector_service,
    settings_service,
)

MESSAGE_CHARS = 8000
_AUTO_REPLY = re.compile(
    r"(?i)^(auto(matic)?[- ]?reply|out of office|undeliverable|delivery status)"
)
_NOREPLY = re.compile(r"(?i)(no-?reply|mailer-daemon|postmaster)@")


def _enqueue_brief_default(inquiry_id: uuid.UUID) -> None:
    from app.workers.tasks import process_inquiry_brief

    process_inquiry_brief.apply_async(args=[str(inquiry_id)], queue="ai")


# Replaced in tests so the brief runs inline.
enqueue_brief: Callable[[uuid.UUID], None] = _enqueue_brief_default


def get_inquiry(db: Session, inquiry_id: uuid.UUID) -> Inquiry:
    inquiry = db.get(Inquiry, inquiry_id)
    if inquiry is None:
        raise NotFound("Inquiry not found")
    return inquiry


def _clean(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())[:limit]
    return text or None


def email_domain(address: str | None) -> str | None:
    if not address or "@" not in address:
        return None
    return address.rsplit("@", 1)[1].lower().strip(".") or None


def business_domain(db: Session, address: str | None) -> str | None:
    """The sender's company domain, or None for personal mailboxes such as gmail.com."""
    domain = email_domain(address)
    personal = settings_service.get(db, "architect_assist").get("personal_email_domains", [])
    if domain is None or domain in personal:
        return None
    return domain


def _website_from(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if not re.match(r"^https?://", value, re.I):
        value = "https://" + value
    return value[:300]


# ------------------------------------------------------------------ create (AA-01)
def create_inquiry(
    db: Session,
    data: dict[str, Any],
    *,
    channel: str,
    raw: dict[str, Any] | None = None,
    user: User | None = None,
    dedupe_basis: str | None = None,
) -> tuple[Inquiry, bool]:
    """Returns (inquiry, created). A repeated form post or e-mail returns the first one."""
    if channel not in INQUIRY_CHANNELS:
        raise AppError(f"Unknown channel '{channel}'", code="validation_error")
    name = _clean(data.get("name"), 200)
    address = contact_service.normalize_email(_clean(data.get("email"), 320))
    phone = _clean(data.get("phone"), 60)
    company = _clean(data.get("company"), 300)
    message = str(data.get("message") or "").strip()[:MESSAGE_CHARS]
    if not (address or phone):
        raise AppError(
            "An inquiry needs an e-mail address or a phone number", code="validation_error"
        )
    if not (name or company or address):
        raise AppError("Give a name or a company", code="validation_error")
    basis = (
        dedupe_basis or f"{channel}|{address or phone}|{' '.join(message.lower().split())[:500]}"
    )
    hash_value = hashlib.sha256(basis.encode()).hexdigest()
    existing = db.scalar(select(Inquiry).where(Inquiry.dedupe_hash == hash_value))
    if existing is not None:
        return existing, False

    domain = business_domain(db, address)
    website = _website_from(_clean(data.get("website"), 300)) or (
        f"https://{domain}" if domain else None
    )
    received = data.get("received_at") or utcnow()
    inquiry = Inquiry(
        channel=channel,
        raw_payload=raw or {},
        name=name,
        email=address,
        phone=phone,
        company=company,
        website=website,
        message=message,
        received_at=received,
        dedupe_hash=hash_value,
        brief_status="pending",
        created_by=user.id if user else None,
    )
    db.add(inquiry)
    db.flush()

    account = _account_for(db, data.get("account_id"), company, domain, name, website)
    contact = _contact_for(db, account, name, address, phone, channel, user)
    sectors = sector_service.match_sectors(db, f"{company or ''} {message[:3000]}")
    if sectors and not sector_service.get_sectors(db, "account", account.id):
        sector_service.add_sectors(db, "account", account.id, sectors, "keyword")
    inquiry.account_id, inquiry.contact_id = account.id, contact.id if contact else None
    db.flush()

    architect, reason = choose_architect(db, sector_service.get_sectors(db, "account", account.id))
    opp = pipeline_service.create_opportunity(
        db,
        {
            "account_id": account.id,
            "title": f"Inquiry: {company or account.name}"[:300],
            "source": "inbound",
            "stage": "lead",
            "primary_contact_id": contact.id if contact else None,
            "owner_id": architect.id if architect else None,
        },
        user,
    )
    inquiry.opportunity_id = opp.id
    contact_service.log_interaction(
        db,
        account_id=account.id,
        type_="email"
        if channel in ("web_form", "email")
        else "call"
        if channel == "phone"
        else "note",
        occurred_at=received,
        subject=f"Inquiry ({channel.replace('_', ' ')}): {company or name or address}"[:500],
        body=message,
        direction="in",
        contact_id=contact.id if contact else None,
        user=user,
        commit=False,
    )
    _assign(db, inquiry, architect, reason)
    db.commit()
    enqueue_brief(inquiry.id)
    return inquiry, True


def _account_for(
    db: Session,
    account_id: Any,
    company: str | None,
    domain: str | None,
    name: str | None,
    website: str | None,
) -> Account:
    if account_id:
        return account_service.get_account(db, uuid.UUID(str(account_id)))
    if domain:
        # Same company domain as an existing account's website: that account.
        same = db.scalar(
            select(Account)
            .where(Account.deleted_at.is_(None), Account.website.ilike(f"%{domain}%"))
            .limit(1)
        )
        if same is not None:
            return same
    label = company or domain or f"{name} (individual)"
    account = account_service.find_or_create(db, label, origin="inquiry")
    if website and not account.website:
        account.website = website
    return account


def _contact_for(
    db: Session,
    account: Account,
    name: str | None,
    address: str | None,
    phone: str | None,
    channel: str,
    user: User | None,
) -> Contact | None:
    contact = contact_service.find_by_email(db, address) if address else None
    if contact is not None:
        if contact.account_id is None:
            contact.account_id = account.id
        if phone and not contact.phone:
            contact.phone = phone
        return contact
    if not (name or address):
        return None
    contact = Contact(
        account_id=account.id,
        name=name or address or "Unknown",
        email=address,
        phone=phone,
        data_source=f"Inquiry ({channel.replace('_', ' ')})",
        consent_status="business_contact",
        created_by=user.id if user else None,
    )
    db.add(contact)
    db.flush()
    return contact


# ------------------------------------------------------------------ routing (AA-03)
def workload(db: Session, user_id: uuid.UUID) -> int:
    """Open inquiries plus open opportunities the architect owns."""
    open_inquiries = db.scalar(
        select(func.count())
        .select_from(Inquiry)
        .where(Inquiry.assigned_architect_id == user_id, Inquiry.status != "closed")
    )
    open_opps = db.scalar(
        select(func.count())
        .select_from(Opportunity)
        .where(
            Opportunity.owner_id == user_id,
            Opportunity.deleted_at.is_(None),
            Opportunity.stage.in_(OPEN_STAGES),
        )
    )
    return int(open_inquiries or 0) + int(open_opps or 0)


def architects(db: Session) -> list[User]:
    return notification_service.users_with_roles(db, "architect")


def choose_architect(db: Session, sectors: list[str]) -> tuple[User | None, str]:
    """An architect who owns one of the sectors, else any architect; least busy first."""
    pool = architects(db)
    if not pool:
        return None, "No active architect: the Directors were told to assign it."
    owners = {u.id for u in sector_service.recipients(db, sectors)} if sectors else set()
    matching = [u for u in pool if u.id in owners]
    candidates = matching or pool
    chosen = min(candidates, key=lambda u: (workload(db, u.id), u.email))
    load = workload(db, chosen.id)
    if matching:
        return chosen, f"Owns sector {', '.join(sectors)}; {load} open item(s)."
    return (
        chosen,
        f"No architect owns {', '.join(sectors) or 'this sector'}; least busy ({load} open).",
    )


def _assign(db: Session, inquiry: Inquiry, architect: User | None, reason: str) -> None:
    inquiry.assigned_architect_id = architect.id if architect else None
    inquiry.routing_reason = reason
    inquiry.status = "assigned" if architect else "new"
    who = [architect] if architect else notification_service.users_with_roles(db, "director")
    title = f"New inquiry: {inquiry.company or inquiry.name or inquiry.email}"
    if not architect:
        title += " (no architect available: please assign)"
    db.flush()
    notification_service.notify_many(
        db,
        who,
        event_type="inquiry_assigned",
        title=title[:300],
        body=(inquiry.message or "")[:500],
        link=f"/pipeline/{inquiry.opportunity_id}",
        dedupe_key=f"inquiry_assigned:{inquiry.id}:{inquiry.assigned_architect_id}",
    )


def reassign(db: Session, inquiry: Inquiry, architect_id: uuid.UUID) -> Inquiry:
    user = db.get(User, architect_id)
    if user is None or not user.is_active or "architect" not in (user.roles or []):
        raise AppError("Choose an active architect", code="validation_error")
    _assign(db, inquiry, user, "Assigned by hand.")
    opp = db.get(Opportunity, inquiry.opportunity_id) if inquiry.opportunity_id else None
    if opp is not None:
        opp.owner_id = user.id
    db.commit()
    return inquiry


def update_status(db: Session, inquiry: Inquiry, status: str) -> Inquiry:
    if status not in INQUIRY_STATUSES:
        raise AppError(f"Unknown status '{status}'", code="validation_error")
    inquiry.status = status
    db.commit()
    return inquiry


def mark_first_contact(
    db: Session, inquiry: Inquiry, user: User, at: datetime | None = None
) -> Inquiry:
    """ENG-05: store when NovuLabs first contacted the lead. The first press counts: pressing
    again does not move the time, so the measured speed cannot be improved afterwards."""
    if inquiry.first_contact_at is not None:
        return inquiry
    now = utcnow()
    when = at or now
    if when.tzinfo is None:
        raise AppError("Give the time with a time zone", code="validation_error")
    if when > now + timedelta(minutes=5):
        raise AppError("The first contact cannot be in the future", code="validation_error")
    if when < inquiry.received_at:
        raise AppError(
            "The first contact cannot be before the inquiry was received",
            code="validation_error",
        )
    inquiry.first_contact_at = when
    inquiry.first_contact_by = user.id
    db.commit()
    return inquiry


def reply_draft(db: Session, inquiry: Inquiry) -> str:
    """Text the architect can copy into their reply (never sent by the system, C6)."""
    architect = (
        db.get(User, inquiry.assigned_architect_id) if inquiry.assigned_architect_id else None
    )
    company = settings_service.get(db, "company_profile").get("name", "NovuLabs")
    greeting = f"Dear {inquiry.name}," if inquiry.name else "Hello,"
    if architect and architect.booking_url:
        times = f"Please choose a time that suits you here: {architect.booking_url}"
    else:
        times = (
            "Could we have a 30-minute call? I can do [PROPOSE 2-3 TIMES], or let me know what "
            "suits you."
        )
    sign = f"{architect.name}\n{company}" if architect else company
    return (
        f"{greeting}\n\nThank you for contacting {company}. I would like to understand your "
        f"needs better before we suggest anything.\n\n{times}\n\nKind regards,\n{sign}"
    )


# ------------------------------------------------------------------ info@ mailbox (AA-01)
def from_email(db: Session, box: Mailbox, raw: bytes) -> Inquiry | None:
    """A new message in the inquiries mailbox becomes an inquiry, unless it is our own mail,
    an auto-reply, or from a contact who already has an open inquiry or opportunity."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(msg, EmailMessage)
    sender_name, sender = parseaddr(str(msg.get("From") or ""))
    sender = (sender or "").lower()
    subject = str(msg.get("Subject") or "")
    if not sender or sender == box.email.lower() or _NOREPLY.search(sender):
        return None
    if _AUTO_REPLY.match(subject) or msg.get("Auto-Submitted", "no").lower() != "no":
        return None
    own_domain = email_domain(box.email)
    if own_domain and email_domain(sender) == own_domain:
        return None
    if _open_for(db, sender):
        return None  # a follow-up e-mail: already logged on the timeline (AM-09)
    from app.services.mailbox_service import _text_body

    try:
        received = parsedate_to_datetime(str(msg.get("Date"))) if msg.get("Date") else utcnow()
    except (TypeError, ValueError):
        received = utcnow()
    if received.tzinfo is None:
        received = received.replace(tzinfo=utcnow().tzinfo)
    message_id = (msg.get("Message-ID") or "").strip()
    body = _text_body(msg)
    inquiry, created = create_inquiry(
        db,
        {
            "name": sender_name or None,
            "email": sender,
            "message": f"{subject}\n\n{body}".strip(),
            "received_at": received,
        },
        channel="email",
        raw={"message_id": message_id, "subject": subject[:500], "mailbox": box.email},
        dedupe_basis=f"email|{message_id}" if message_id else None,
    )
    return inquiry if created else None


def _open_for(db: Session, address: str) -> bool:
    since = utcnow() - timedelta(days=60)
    return bool(
        db.scalar(
            select(Inquiry.id)
            .where(
                Inquiry.email == address,
                Inquiry.status != "closed",
                Inquiry.received_at >= since,
            )
            .limit(1)
        )
    )


def search_filter(q: str) -> Any:
    like = f"%{q}%"
    return or_(
        Inquiry.name.ilike(like),
        Inquiry.email.ilike(like),
        Inquiry.company.ilike(like),
        Inquiry.message.ilike(like),
    )


def received_since(hours: int) -> datetime:
    return utcnow() - timedelta(hours=hours)
