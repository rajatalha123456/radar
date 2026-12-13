"""Replies and bounces for outreach (PL-05, NFR-06).

Mailboxes switched on for outreach are read over IMAP with the other mailboxes (job
`mailbox_poll`). A message is matched to an enrolment by In-Reply-To / References (our own
Message-IDs) or, failing that, by the sender's address.

- A bounce (mailer-daemon, delivery report, X-Failed-Recipients) marks the contact's address
  as bounced, adds it to the suppression list and stops its sequences.
- Any reply stops every active sequence for that contact, is stored, and is classified by AI
  into Interested / Not now / Wrong person / Unsubscribe / Out of office / Other. A person can
  change the category. Interested opens an opportunity and alerts its owner; Unsubscribe adds
  the address to the suppression list. Suggested answers are drafts to copy, never sent (C6).
"""

import email
import email.policy
import logging
import re
import uuid
from collections.abc import Callable
from datetime import timedelta
from email.message import EmailMessage
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.core.db import utcnow
from app.core.errors import AppError, Conflict
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Account, Contact, Opportunity, ProductLead
from app.models.core import User
from app.models.kb import KBItem
from app.models.mail import Mailbox
from app.models.outreach import REPLY_CATEGORIES, Enrollment, OutreachMessage, Sequence
from app.services import (
    kb_service,
    notification_service,
    outreach_service,
    pipeline_service,
)
from app.services.mailbox_service import _text_body, addresses

log = logging.getLogger(__name__)

_MSGID = re.compile(r"<[^<>\s]+>")
_FINAL_RCPT = re.compile(r"(?im)^(?:final|original)-recipient:\s*rfc822;\s*<?([^\s>]+)>?")
_DAEMON = ("mailer-daemon@", "postmaster@", "mail-daemon@")


def _enqueue_default(message_id: uuid.UUID) -> None:
    from app.workers.tasks import classify_reply

    classify_reply.delay(str(message_id))


enqueue_classify: Callable[[uuid.UUID], None] = _enqueue_default


# ------------------------------------------------------------------ matching
def _referenced_ids(msg: EmailMessage) -> list[str]:
    values = " ".join(str(msg.get(h) or "") for h in ("In-Reply-To", "References"))
    return _MSGID.findall(values)


def _enrollment_for(
    db: Session, refs: list[str], sender: str | None
) -> tuple[Enrollment | None, OutreachMessage | None]:
    if refs:
        out = db.scalar(
            select(OutreachMessage)
            .where(OutreachMessage.message_id.in_(refs), OutreachMessage.direction == "out")
            .order_by(OutreachMessage.created_at.desc())
            .limit(1)
        )
        if out is not None and out.enrollment_id:
            return db.get(Enrollment, out.enrollment_id), out
    if sender:
        enr = db.scalar(
            select(Enrollment)
            .join(Contact, Contact.id == Enrollment.contact_id)
            .where(Contact.email == sender)
            .order_by((Enrollment.status == "active").desc(), Enrollment.created_at.desc())
            .limit(1)
        )
        return enr, None
    return None, None


def is_bounce(msg: EmailMessage) -> bool:
    sender = " ".join(addresses(msg, "From", "Return-Path")).lower()
    return (
        any(d in sender for d in _DAEMON)
        or msg.get_content_type() == "multipart/report"
        or bool(msg.get("X-Failed-Recipients"))
    )


def _bounced_address(msg: EmailMessage, raw: bytes) -> str | None:
    failed = str(msg.get("X-Failed-Recipients") or "").strip().lower()
    if failed and "@" in failed:
        return failed.split(",")[0].strip()
    m = _FINAL_RCPT.search(raw.decode("utf-8", errors="replace"))
    return m.group(1).strip().lower() if m else None


# ------------------------------------------------------------------ IMAP entry point
def handle_inbound(db: Session, box: Mailbox, raw: bytes) -> OutreachMessage | None:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(msg, EmailMessage)
    message_id = (msg.get("Message-ID") or "").strip()[:500] or None
    if message_id and db.scalar(
        select(OutreachMessage.id).where(OutreachMessage.message_id == message_id)
    ):
        return None
    if is_bounce(msg):
        address = _bounced_address(msg, raw)
        enr, _ = _enrollment_for(db, _referenced_ids(msg), address)
        if enr is None and address is None:
            return None
        return record_bounce(db, enr, address, box, message_id, str(msg.get("Subject") or ""))
    sender = next(iter(addresses(msg, "From")), None)
    if sender == box.email.lower():
        return None
    enr, _ = _enrollment_for(db, _referenced_ids(msg), sender)
    if enr is None:
        return None
    return record_reply(
        db,
        enr,
        from_email=sender,
        subject=str(msg.get("Subject") or "")[:500],
        body=_text_body(msg),
        message_id=message_id,
        in_reply_to=str(msg.get("In-Reply-To") or "")[:500] or None,
        mailbox=box,
        is_ooo=_auto_reply(msg),
    )


def _auto_reply(msg: EmailMessage) -> bool:
    auto = str(msg.get("Auto-Submitted") or "").lower()
    return (
        (auto not in ("", "no")) or bool(msg.get("X-Autoreply")) or bool(msg.get("X-Autorespond"))
    )


# ------------------------------------------------------------------ bounces (NFR-06)
def record_bounce(
    db: Session,
    enr: Enrollment | None,
    address: str | None,
    box: Mailbox | None,
    message_id: str | None,
    subject: str,
) -> OutreachMessage:
    contact = db.get(Contact, enr.contact_id) if enr else None
    if contact is None and address:
        contact = db.scalar(
            select(Contact).where(Contact.email == address, Contact.deleted_at.is_(None))
        )
    address = address or (contact.email if contact else None)
    if contact is not None:
        contact.email_bounced_at = utcnow()
        for other in db.scalars(
            select(Enrollment).where(
                Enrollment.contact_id == contact.id, Enrollment.status == "active"
            )
        ):
            outreach_service.stop(other, "bounced", "the address bounced")
    if enr is not None and enr.status == "active":
        outreach_service.stop(enr, "bounced", "the address bounced")
    if address:  # after the stops above, so they keep the "bounced" status
        outreach_service.suppress(db, email=address, reason="bounce", commit=False)
    row = OutreachMessage(
        enrollment_id=enr.id if enr else None,
        contact_id=contact.id if contact else None,
        mailbox_id=box.id if box else None,
        direction="in",
        from_email=address,
        subject=subject[:500],
        body="Delivery failure report",
        message_id=message_id,
        status="received",
        sent_at=utcnow(),
        is_bounce=True,
        ai_status="none",
    )
    db.add(row)
    db.commit()
    return row


# ------------------------------------------------------------------ replies
def record_reply(
    db: Session,
    enr: Enrollment,
    *,
    from_email: str | None,
    subject: str,
    body: str,
    message_id: str | None = None,
    in_reply_to: str | None = None,
    mailbox: Mailbox | None = None,
    is_ooo: bool = False,
    user: User | None = None,
) -> OutreachMessage:
    """Store a reply and stop the contact's sequences (any reply stops the sequence)."""
    contact = db.get(Contact, enr.contact_id)
    for other in db.scalars(
        select(Enrollment).where(
            Enrollment.contact_id == enr.contact_id, Enrollment.status == "active"
        )
    ):
        outreach_service.stop(other, "replied", "the contact replied")
    if enr.product_lead_id:
        lead = db.get(ProductLead, enr.product_lead_id)
        if lead is not None and lead.status in ("new", "qualified", "contacted"):
            lead.status = "replied"
    account = db.get(Account, contact.account_id) if contact and contact.account_id else None
    row = OutreachMessage(
        enrollment_id=enr.id,
        contact_id=enr.contact_id,
        mailbox_id=mailbox.id if mailbox else enr.mailbox_id,
        direction="in",
        from_email=from_email or (contact.email if contact else None),
        subject=(subject or "(no subject)")[:500],
        body=(body or "")[:8000],
        message_id=message_id,
        in_reply_to=in_reply_to,
        status="received",
        sent_at=utcnow(),
        details={"recorded_by": user.name} if user else {},
    )
    db.add(row)
    db.flush()
    if is_ooo:
        row.reply_category, row.category_set_by, row.ai_status = "out_of_office", "ai", "done"
    elif account is not None and account.confidential:
        row.ai_status = "needs_review"
        row.ai_error = "Confidential account: the reply is not sent to the AI (Section 7)."
    else:
        row.ai_status = "pending"
    db.commit()
    seq = db.get(Sequence, enr.sequence_id)
    owner = _owner(db, seq, account)
    if owner is not None:
        notification_service.notify(
            db,
            owner,
            event_type="outreach_reply",
            title=f"Reply from {contact.name if contact else from_email}",
            body=(subject or "")[:200],
            link="/product-lane?tab=replies",
            dedupe_key=f"outreach_reply:{row.id}",
        )
    if row.ai_status == "pending":
        enqueue_classify(row.id)
    return row


def _owner(db: Session, seq: Sequence | None, account: Account | None) -> User | None:
    for uid in (account.owner_id if account else None, seq.owner_id if seq else None):
        if uid:
            user = db.get(User, uid)
            if user is not None and user.is_active:
                return user
    return None


def classify(db: Session, message_id: uuid.UUID, llm: LLMService | None = None) -> str:
    row = db.get(OutreachMessage, message_id)
    if row is None or row.direction != "in" or row.is_bounce:
        return "skipped"
    if row.category_set_by == "user":
        return "user"
    enr = db.get(Enrollment, row.enrollment_id) if row.enrollment_id else None
    seq = db.get(Sequence, enr.sequence_id) if enr else None
    product = db.get(KBItem, seq.product_kb_id) if seq and seq.product_kb_id else None
    try:
        run = (llm or LLMService(db)).run(
            "reply_classify",
            {
                "product": product.title if product else "",
                "subject": row.subject,
                "reply": row.body[:4000] or "(empty)",
            },
            data_level="internal",
            known_names=kb_service.known_names(db),
            entity_type="message",
            entity_id=row.id,
        )
    except AIUnavailable as exc:
        row.ai_status, row.ai_error = "ai_unavailable", str(exc)[:2000]
        db.commit()
        return row.ai_status
    except (QuotaWait, QuotaExhausted) as exc:
        row.ai_status, row.ai_error = "waiting_quota", str(exc)[:2000]
        db.commit()
        raise
    if run.status == "waiting_quota":
        row.ai_status = "waiting_quota"
        db.commit()
        assert run.retry_at is not None
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        row.ai_status = "needs_review"
        row.ai_error = ("reply_classify: " + "; ".join(run.errors[-3:]))[:2000]
        db.commit()
        return row.ai_status
    out = run.output
    row.reply_confidence = float(out.get("confidence") or 0)
    row.suggested_reply = (out.get("suggested_reply") or "")[:4000] or None
    row.ai_status = "done"
    row.ai_error = None
    row.details = {**(row.details or {}), "reason": out.get("reason")}
    apply_category(db, row, str(out.get("category") or "other"), by="ai")
    return row.reply_category or "other"


def apply_category(
    db: Session, row: OutreachMessage, category: str, *, by: str, user: User | None = None
) -> OutreachMessage:
    if category not in REPLY_CATEGORIES:
        raise AppError(f"Unknown category '{category}'", code="validation_error")
    if row.direction != "in" or row.is_bounce:
        raise Conflict("Only replies have a category")
    row.reply_category = category
    row.category_set_by = by
    contact = db.get(Contact, row.contact_id) if row.contact_id else None
    if category == "unsubscribe" and contact is not None and contact.email:
        outreach_service.suppress(
            db, email=contact.email, reason="unsubscribe", note="asked in a reply", commit=False
        )
        contact.do_not_contact = True
    if category == "interested" and row.opportunity_id is None:
        opp = _open_opportunity(db, row, contact, user)
        if opp is not None:
            row.opportunity_id = opp.id
    db.commit()
    return row


def _open_opportunity(
    db: Session, row: OutreachMessage, contact: Contact | None, user: User | None
) -> Opportunity | None:
    if contact is None or contact.account_id is None:
        return None
    enr = db.get(Enrollment, row.enrollment_id) if row.enrollment_id else None
    seq = db.get(Sequence, enr.sequence_id) if enr else None
    product = db.get(KBItem, seq.product_kb_id) if seq and seq.product_kb_id else None
    account = db.get(Account, contact.account_id)
    assert account is not None
    existing = db.scalar(
        select(Opportunity).where(
            Opportunity.account_id == account.id,
            Opportunity.source == "outreach",
            Opportunity.deleted_at.is_(None),
            Opportunity.closed_at.is_(None),
            or_(Opportunity.ref_id == (seq.id if seq else None), Opportunity.ref_id.is_(None)),
        )
    )
    if existing is not None:
        return existing
    owner = _owner(db, seq, account)
    opp = pipeline_service.create_opportunity(
        db,
        {
            "account_id": account.id,
            "title": f"{product.title if product else 'Product'} - {account.name}"[:300],
            "source": "outreach",
            "products": [product.title] if product else [],
            "primary_contact_id": contact.id,
            "owner_id": owner.id if owner else None,
            "ref_type": "sequence" if seq else None,
            "ref_id": seq.id if seq else None,
        },
        user,
    )
    if enr is not None and enr.product_lead_id:
        lead = db.get(ProductLead, enr.product_lead_id)
        if lead is not None:
            lead.status = (
                "qualified" if lead.status in ("new", "contacted", "replied") else lead.status
            )
    if owner is not None:
        notification_service.notify(
            db,
            owner,
            event_type="outreach_interested",
            title=f"Interested: {contact.name} at {account.name}",
            body=(row.body or "")[:300],
            link=opportunity_link(owner, opp),
            dedupe_key=f"outreach_interested:{row.id}",
        )
    return opp


def opportunity_link(user: User, opp: Opportunity) -> str:
    """The workspace is Architect Assist; others (e.g. Marketing) see it on the account."""
    if has_permission(user.roles, Area.ARCHITECT_ASSIST, Level.R):
        return f"/pipeline/{opp.id}"
    return f"/accounts/{opp.account_id}"


def requeue_pending(db: Session) -> int:
    ids = list(
        db.scalars(
            select(OutreachMessage.id)
            .where(
                OutreachMessage.direction == "in",
                OutreachMessage.ai_status.in_(("pending", "waiting_quota", "ai_unavailable")),
                OutreachMessage.created_at >= utcnow() - timedelta(days=7),
            )
            .limit(100)
        )
    )
    for mid in ids:
        enqueue_classify(mid)
    return len(ids)


def message_rows(db: Session, rows: list[OutreachMessage]) -> list[dict[str, Any]]:
    contacts = {
        c.id: c
        for c in db.scalars(
            select(Contact).where(Contact.id.in_({r.contact_id for r in rows if r.contact_id}))
        )
    }
    accounts = {
        a.id: a.name
        for a in db.scalars(
            select(Account).where(
                Account.id.in_({c.account_id for c in contacts.values() if c.account_id})
            )
        )
    }
    enrollments = {
        e.id: e
        for e in db.scalars(
            select(Enrollment).where(
                Enrollment.id.in_({r.enrollment_id for r in rows if r.enrollment_id})
            )
        )
    }
    seqs = {
        s.id: s.name
        for s in db.scalars(
            select(Sequence).where(Sequence.id.in_({e.sequence_id for e in enrollments.values()}))
        )
    }
    out = []
    for r in rows:
        c = contacts.get(r.contact_id) if r.contact_id else None
        e = enrollments.get(r.enrollment_id) if r.enrollment_id else None
        out.append(
            {
                "id": r.id,
                "enrollment_id": r.enrollment_id,
                "sequence_id": e.sequence_id if e else None,
                "sequence_name": seqs.get(e.sequence_id) if e else None,
                "contact_id": r.contact_id,
                "contact_name": c.name if c else None,
                "account_id": c.account_id if c else None,
                "account_name": accounts.get(c.account_id) if c and c.account_id else None,
                "direction": r.direction,
                "step_no": r.step_no,
                "to_email": r.to_email,
                "from_email": r.from_email,
                "subject": r.subject,
                "body": r.body,
                "status": r.status,
                "error": r.error,
                "sent_at": r.sent_at,
                "is_bounce": r.is_bounce,
                "reply_category": r.reply_category,
                "reply_confidence": r.reply_confidence,
                "suggested_reply": r.suggested_reply,
                "ai_status": r.ai_status,
                "ai_error": r.ai_error,
                "category_set_by": r.category_set_by,
                "opportunity_id": r.opportunity_id,
            }
        )
    return out
