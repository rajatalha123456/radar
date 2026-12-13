"""Product Lane sequences (PL-04), suppression list (PL-06) and unsubscribe.

Safety rules (C6, NFR-06, Phase 4 brief):
- A sequence sends nothing until a Director or Admin approves it. Any change to its name,
  product or steps sends an approved sequence back to draft; it must be approved again.
- Enrolment skips contacts without an e-mail, marked do-not-contact, bounced, suppressed (by
  address or domain) or already in another active sequence.
- Every e-mail carries an unsubscribe link; one click (GET page + POST, or the
  List-Unsubscribe-Post header) suppresses the address and stops all of its sequences.
- Templates may use only the variables in TEMPLATE_VARS, checked when saved.
"""

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Account, Contact, ProductLead
from app.models.assist import Holiday
from app.models.core import User
from app.models.kb import KBItem
from app.models.mail import Mailbox
from app.models.outreach import (
    SUPPRESSION_REASONS,
    Enrollment,
    OutreachMessage,
    Sequence,
    SequenceStep,
    Suppression,
)
from app.services import notification_service, settings_service
from app.services.business_days import PKT

TEMPLATE_VARS = ("first_name", "name", "company", "product", "sender_name", "first_line")
_VAR = re.compile(r"\{\{\s*([a-zA-Z_]+)\s*\}\}")
MAX_STEPS = 10
STOP_STATUSES = ("replied", "stopped", "completed", "bounced", "unsubscribed")


# ------------------------------------------------------------------ templates
def template_errors(text: str) -> list[str]:
    return sorted({v for v in _VAR.findall(text or "") if v not in TEMPLATE_VARS})


def render(text: str, ctx: dict[str, str]) -> str:
    out = _VAR.sub(lambda m: ctx.get(m.group(1), ""), text or "")
    # A blank {{first_line}} must not leave an empty paragraph behind.
    out = re.sub(r"[ \t]+\n", "\n", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def first_name(name: str | None) -> str:
    parts = (name or "").replace(".", " ").split()
    titles = {"mr", "mrs", "ms", "dr", "engr", "prof", "syed", "sir", "madam"}
    for part in parts:
        if part.lower() not in titles:
            return part
    return parts[0] if parts else "there"


def context_for(
    db: Session, seq: Sequence, contact: Contact | None, mailbox: Mailbox | None
) -> dict[str, str]:
    product = db.get(KBItem, seq.product_kb_id) if seq.product_kb_id else None
    account = db.get(Account, contact.account_id) if contact and contact.account_id else None
    owner = db.get(User, seq.owner_id) if seq.owner_id else None
    return {
        "first_name": first_name(contact.name) if contact else "there",
        "name": contact.name if contact else "",
        "company": account.name if account else "your organisation",
        "product": product.title if product else "",
        "sender_name": owner.name if owner else (mailbox.email if mailbox else ""),
        "first_line": "",
    }


def footer(db: Session, product: str, token: str) -> str:
    cfg = settings_service.get(db, "outreach")
    company = settings_service.get(db, "company_profile")
    text = str(cfg.get("footer") or "").format(
        product=product or "our products",
        company=company.get("name", ""),
        address=company.get("address", ""),
    )
    return f"--\n{text}\nUnsubscribe: {unsubscribe_url(token)}"


def unsubscribe_url(token: str) -> str:
    base = get_settings().app_base_url.rstrip("/")
    return f"{base}/api/v1/inbound/unsubscribe/{token}"


# ------------------------------------------------------------------ sending window
@dataclass
class Window:
    start: time
    end: time
    days: set[int]
    holidays: set[date]

    def is_open_day(self, day: date) -> bool:
        return day.weekday() in self.days and day not in self.holidays

    def is_open(self, moment: datetime) -> bool:
        local = moment.astimezone(PKT)
        return self.is_open_day(local.date()) and self.start <= local.time() < self.end

    def next_open(self, moment: datetime) -> datetime:
        """`moment` itself if the window is open, else the next opening time (PKT)."""
        if self.is_open(moment):
            return moment
        local = moment.astimezone(PKT)
        day = local.date()
        if self.is_open_day(day) and local.time() < self.start:
            return datetime.combine(day, self.start, PKT)
        for _ in range(400):
            day += timedelta(days=1)
            if self.is_open_day(day):
                return datetime.combine(day, self.start, PKT)
        raise AppError("The outreach window has no working day", code="invalid_settings")

    def day_start(self, moment: datetime) -> datetime:
        return datetime.combine(moment.astimezone(PKT).date(), time.min, PKT)


def _parse_time(value: str, default: time) -> time:
    try:
        h, m = str(value).split(":")
        return time(int(h), int(m))
    except (ValueError, TypeError):
        return default


def window(db: Session) -> Window:
    cfg = settings_service.get(db, "outreach")
    holidays = set(db.scalars(select(Holiday.date))) if cfg.get("skip_holidays", True) else set()
    end = str(cfg.get("window_end") or "17:00")
    return Window(
        start=_parse_time(cfg.get("window_start", "10:00"), time(10, 0)),
        end=time(23, 59, 59) if end in ("24:00", "23:59") else _parse_time(end, time(17, 0)),
        days={int(d) for d in cfg.get("working_days", [0, 1, 2, 3, 4])},
        holidays=holidays,
    )


# ------------------------------------------------------------------ suppression (PL-06)
def _domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].lower() if "@" in email else ""


def suppression_reason(db: Session, email: str | None) -> str | None:
    if not email:
        return None
    email = email.strip().lower()
    row = db.scalar(
        select(Suppression).where(
            or_(Suppression.email == email, Suppression.domain == _domain(email))
        )
    )
    return row.reason if row else None


def suppress(
    db: Session,
    *,
    email: str | None = None,
    domain: str | None = None,
    reason: str,
    note: str | None = None,
    commit: bool = True,
) -> Suppression:
    if reason not in SUPPRESSION_REASONS:
        raise AppError(f"Unknown reason '{reason}'", code="validation_error")
    email = (email or "").strip().lower() or None
    domain = (domain or "").strip().lower().removeprefix("@") or None
    if bool(email) == bool(domain):
        raise AppError("Give either an e-mail address or a domain", code="validation_error")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise AppError("Not an e-mail address", code="validation_error")
    if domain and not re.fullmatch(r"[a-z0-9.\-]+\.[a-z]{2,}", domain):
        raise AppError("Not a domain name", code="validation_error")
    row = db.scalar(
        select(Suppression).where(
            Suppression.email == email if email else Suppression.domain == domain
        )
    )
    if row is None:
        row = Suppression(email=email, domain=domain, reason=reason, note=note, added_at=utcnow())
        db.add(row)
        db.flush()
    # Stop every active sequence for the address or domain.
    contacts = select(Contact.id).where(
        Contact.email == email if email else Contact.email.like(f"%@{domain}")
    )
    for enr in db.scalars(
        select(Enrollment).where(Enrollment.status == "active", Enrollment.contact_id.in_(contacts))
    ):
        stop(enr, "unsubscribed" if reason == "unsubscribe" else "stopped", f"suppressed: {reason}")
    if commit:
        db.commit()
    return row


def remove_suppression(db: Session, row: Suppression) -> None:
    if row.reason not in ("manual", "do_not_contact"):
        raise Conflict("Unsubscribes and bounces stay on the list; only manual entries go")
    db.delete(row)
    db.commit()


def stop(enr: Enrollment, status: str, reason: str) -> None:
    if enr.status == "active":
        enr.status = status
        enr.stop_reason = reason[:500]
        enr.next_send_at = None


def unsubscribe(db: Session, token: str) -> Enrollment:
    enr = db.scalar(select(Enrollment).where(Enrollment.unsubscribe_token == token))
    if enr is None:
        raise NotFound("This unsubscribe link is not valid")
    contact = db.get(Contact, enr.contact_id)
    if contact is not None and contact.email:
        suppress(
            db, email=contact.email, reason="unsubscribe", note="unsubscribe link", commit=False
        )
        contact.do_not_contact = True
    stop(enr, "unsubscribed", "unsubscribe link")
    db.commit()
    return enr


# ------------------------------------------------------------------ sequences
def get_sequence(db: Session, sequence_id: uuid.UUID) -> Sequence:
    seq = db.get(Sequence, sequence_id)
    if seq is None:
        raise NotFound("Sequence not found")
    return seq


def steps(db: Session, seq: Sequence) -> list[SequenceStep]:
    return list(
        db.scalars(
            select(SequenceStep)
            .where(SequenceStep.sequence_id == seq.id)
            .order_by(SequenceStep.step_no)
        )
    )


def _check_steps(items: list[dict[str, Any]]) -> None:
    if len(items) > MAX_STEPS:
        raise AppError(f"At most {MAX_STEPS} steps", code="validation_error")
    for i, step in enumerate(items, start=1):
        subject = str(step.get("subject_template") or "").strip()
        body = str(step.get("body_template") or "").strip()
        if not subject or not body:
            raise AppError(f"Step {i} needs a subject and a body", code="validation_error")
        bad = template_errors(subject + "\n" + body)
        if bad:
            raise AppError(
                f"Step {i} uses unknown variables: {', '.join(bad)}. "
                f"Allowed: {', '.join(TEMPLATE_VARS)}",
                code="validation_error",
            )
        delay = int(step.get("delay_days") or 0)
        if delay < 0 or delay > 60 or (i > 1 and delay < 1):
            raise AppError(
                f"Step {i}: wait 1 to 60 days after the previous step", code="validation_error"
            )


def _replace_steps(db: Session, seq: Sequence, items: list[dict[str, Any]]) -> None:
    _check_steps(items)
    db.execute(delete(SequenceStep).where(SequenceStep.sequence_id == seq.id))
    db.flush()
    for i, step in enumerate(items, start=1):
        db.add(
            SequenceStep(
                sequence_id=seq.id,
                step_no=i,
                delay_days=0 if i == 1 else int(step.get("delay_days") or 1),
                subject_template=str(step["subject_template"]).strip()[:300],
                body_template=str(step["body_template"]).strip(),
            )
        )


def _check_product(db: Session, product_id: uuid.UUID | None) -> None:
    if product_id is None:
        return
    item = db.get(KBItem, product_id)
    if item is None or item.deleted_at is not None or item.type != "product":
        raise AppError("Choose a product from the knowledge base", code="validation_error")


def create_sequence(db: Session, data: dict[str, Any], user: User) -> Sequence:
    _check_product(db, data.get("product_kb_id"))
    seq = Sequence(
        name=data["name"].strip()[:200],
        product_kb_id=data.get("product_kb_id"),
        personalize=bool(data.get("personalize", True)),
        notes=data.get("notes"),
        owner_id=user.id,
        created_by=user.id,
        status="draft",
    )
    db.add(seq)
    db.flush()
    _replace_steps(db, seq, data.get("steps") or [])
    db.commit()
    return seq


def update_sequence(db: Session, seq: Sequence, changes: dict[str, Any], user: User) -> Sequence:
    changed = False
    if "product_kb_id" in changes:
        _check_product(db, changes["product_kb_id"])
    for key in ("name", "product_kb_id", "personalize", "notes"):
        if key in changes and changes[key] is not None and getattr(seq, key) != changes[key]:
            setattr(seq, key, changes[key])
            changed = changed or key != "notes"
    if changes.get("steps") is not None:
        _replace_steps(db, seq, changes["steps"])
        changed = True
    if changed and seq.status != "draft":
        # Safety: an edited sequence is not the one that was approved.
        seq.status = "draft"
        seq.approved_by = None
        seq.approved_at = None
        seq.submitted_at = None
    db.commit()
    return seq


def submit(db: Session, seq: Sequence, user: User) -> Sequence:
    if seq.status == "approved":
        raise Conflict("The sequence is already approved")
    if not steps(db, seq):
        raise AppError("Add at least one step first", code="validation_error")
    seq.submitted_at = utcnow()
    db.commit()
    reviewers = notification_service.users_with_roles(db, "director", "admin")
    notification_service.notify_many(
        db,
        [u for u in reviewers if u.id != user.id],
        event_type="sequence_review",
        title=f"Sequence to approve: {seq.name}",
        body=f"{user.name} asks for approval before any e-mail is sent.",
        link=f"/product-lane?tab=sequences&sequence={seq.id}",
        dedupe_key=f"sequence_review:{seq.id}:{seq.submitted_at.isoformat()}",
    )
    return seq


def approve(db: Session, seq: Sequence, user: User) -> Sequence:
    if not has_permission(user.roles, Area.PRODUCT_LANE, Level.A):
        raise Forbidden("Only a Director or Admin can approve a sequence")
    if not steps(db, seq):
        raise AppError("The sequence has no steps", code="validation_error")
    seq.status = "approved"
    seq.approved_by = user.id
    seq.approved_at = utcnow()
    db.commit()
    return seq


def pause(db: Session, seq: Sequence, user: User) -> Sequence:
    """Pausing stops sending at once; resuming needs a new approval."""
    if seq.status != "approved":
        raise Conflict("Only an approved sequence can be paused")
    seq.status = "paused"
    db.commit()
    return seq


# ------------------------------------------------------------------ enrolment
def outreach_mailboxes(db: Session) -> list[Mailbox]:
    return list(
        db.scalars(
            select(Mailbox)
            .where(Mailbox.use_for_outreach.is_(True), Mailbox.is_active.is_(True))
            .order_by(Mailbox.email)
        )
    )


def skip_reason(db: Session, contact: Contact | None) -> str | None:
    if contact is None or contact.deleted_at is not None:
        return "no e-mail address"
    if not contact.email:
        return "no e-mail address"
    if contact.do_not_contact:
        return "marked do-not-contact"
    if contact.email_bounced_at is not None:
        return "address bounced"
    if reason := suppression_reason(db, contact.email):
        return f"on the suppression list ({reason})"
    if db.scalar(
        select(Enrollment.id).where(
            Enrollment.contact_id == contact.id, Enrollment.status == "active"
        )
    ):
        return "already in an active sequence"
    return None


def enroll(
    db: Session,
    seq: Sequence,
    user: User,
    *,
    mailbox_id: uuid.UUID,
    lead_ids: list[uuid.UUID] | None = None,
    contact_ids: list[uuid.UUID] | None = None,
) -> dict[str, Any]:
    box = db.get(Mailbox, mailbox_id)
    if box is None or not box.use_for_outreach or not box.is_active:
        raise AppError("Choose an active mailbox switched on for outreach", code="validation_error")
    if not box.smtp_host:
        raise AppError("The mailbox has no SMTP host", code="validation_error")
    targets: list[tuple[Contact | None, ProductLead | None, str]] = []
    for lead_id in lead_ids or []:
        lead = db.get(ProductLead, lead_id)
        if lead is None:
            targets.append((None, None, str(lead_id)))
            continue
        if seq.product_kb_id and lead.product_kb_id != seq.product_kb_id:
            account = db.get(Account, lead.account_id)
            targets.append((None, lead, account.name if account else str(lead_id)))
            continue
        contact = db.get(Contact, lead.contact_id) if lead.contact_id else None
        account = db.get(Account, lead.account_id)
        targets.append((contact, lead, account.name if account else str(lead.id)))
    for contact_id in contact_ids or []:
        contact = db.get(Contact, contact_id)
        targets.append((contact, None, contact.name if contact else str(contact_id)))

    w = window(db)
    start = w.next_open(utcnow())
    enrolled: list[uuid.UUID] = []
    skipped: list[dict[str, str]] = []
    seen: set[uuid.UUID] = set()
    for contact, lead, label in targets:
        if lead is not None and seq.product_kb_id and lead.product_kb_id != seq.product_kb_id:
            skipped.append({"name": label, "reason": "lead is for another product"})
            continue
        if contact is not None and contact.id in seen:
            continue
        reason = skip_reason(db, contact)
        if reason:
            skipped.append({"name": label, "reason": reason})
            continue
        assert contact is not None
        seen.add(contact.id)
        enr = Enrollment(
            sequence_id=seq.id,
            contact_id=contact.id,
            product_lead_id=lead.id if lead else None,
            mailbox_id=box.id,
            current_step=0,
            status="active",
            next_send_at=start,
            unsubscribe_token=secrets.token_urlsafe(32),
            created_by=user.id,
        )
        db.add(enr)
        db.flush()
        enrolled.append(enr.id)
    db.commit()
    return {"enrolled": len(enrolled), "skipped": skipped, "enrollment_ids": enrolled}


def stop_enrollment(db: Session, enr: Enrollment, user: User) -> Enrollment:
    if enr.status != "active":
        raise Conflict("The enrolment is not active")
    stop(enr, "stopped", f"stopped by {user.name}")
    db.commit()
    return enr


def preview(
    db: Session, seq: Sequence, contact_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    contact = db.get(Contact, contact_id) if contact_id else None
    box = next(iter(outreach_mailboxes(db)), None)
    ctx = context_for(db, seq, contact, box)
    ctx["first_line"] = "[AI first line for this person, written when the step is sent]"
    out = []
    for step in steps(db, seq):
        out.append(
            {
                "step_no": step.step_no,
                "delay_days": step.delay_days,
                "subject": render(step.subject_template, ctx),
                "body": render(step.body_template, ctx)
                + "\n\n"
                + footer(db, ctx["product"], "PREVIEW-TOKEN"),
            }
        )
    return out


# ------------------------------------------------------------------ listing helpers
def sequence_rows(db: Session, seqs: list[Sequence]) -> list[dict[str, Any]]:
    ids = [s.id for s in seqs]
    counts: dict[tuple[uuid.UUID, str], int] = {
        (sid, status): n
        for sid, status, n in db.execute(
            select(Enrollment.sequence_id, Enrollment.status, func.count())
            .where(Enrollment.sequence_id.in_(ids))
            .group_by(Enrollment.sequence_id, Enrollment.status)
        ).all()
    }
    sent = dict(
        db.execute(
            select(Enrollment.sequence_id, func.count(OutreachMessage.id))
            .join(OutreachMessage, OutreachMessage.enrollment_id == Enrollment.id)
            .where(Enrollment.sequence_id.in_(ids), OutreachMessage.direction == "out")
            .group_by(Enrollment.sequence_id)
        ).all()
    )
    users = {u.id: u.name for u in db.scalars(select(User))}
    products = {
        p.id: p.title
        for p in db.scalars(select(KBItem).where(KBItem.id.in_({s.product_kb_id for s in seqs})))
    }
    out = []
    for s in seqs:
        out.append(
            {
                "id": s.id,
                "name": s.name,
                "product_kb_id": s.product_kb_id,
                "product_title": products.get(s.product_kb_id) if s.product_kb_id else None,
                "status": s.status,
                "personalize": s.personalize,
                "notes": s.notes,
                "owner_id": s.owner_id,
                "owner_name": users.get(s.owner_id) if s.owner_id else None,
                "submitted_at": s.submitted_at,
                "approved_by": s.approved_by,
                "approved_by_name": users.get(s.approved_by) if s.approved_by else None,
                "approved_at": s.approved_at,
                "steps": [
                    {
                        "step_no": st.step_no,
                        "delay_days": st.delay_days,
                        "subject_template": st.subject_template,
                        "body_template": st.body_template,
                    }
                    for st in steps(db, s)
                ],
                "enrollment_counts": {
                    status: counts.get((s.id, status), 0) for status in ("active",) + STOP_STATUSES
                },
                "messages_sent": sent.get(s.id, 0),
                "created_at": s.created_at,
            }
        )
    return out


def enrollment_rows(db: Session, rows: list[Enrollment]) -> list[dict[str, Any]]:
    contacts = {
        c.id: c
        for c in db.scalars(select(Contact).where(Contact.id.in_({r.contact_id for r in rows})))
    }
    accounts = {
        a.id: a.name
        for a in db.scalars(
            select(Account).where(
                Account.id.in_({c.account_id for c in contacts.values() if c.account_id})
            )
        )
    }
    boxes = {b.id: b.email for b in db.scalars(select(Mailbox))}
    out = []
    for r in rows:
        c = contacts.get(r.contact_id)
        out.append(
            {
                "id": r.id,
                "sequence_id": r.sequence_id,
                "contact_id": r.contact_id,
                "contact_name": c.name if c else "",
                "contact_email": c.email if c else None,
                "account_name": accounts.get(c.account_id) if c and c.account_id else None,
                "product_lead_id": r.product_lead_id,
                "mailbox_id": r.mailbox_id,
                "mailbox_email": boxes.get(r.mailbox_id),
                "current_step": r.current_step,
                "status": r.status,
                "next_send_at": r.next_send_at,
                "stop_reason": r.stop_reason,
                "created_at": r.created_at,
            }
        )
    return out
