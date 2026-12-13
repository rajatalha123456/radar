"""Sending due sequence steps (PL-04), every 5 minutes (job `outreach_send`).

For each active enrolment whose next step is due, in order:
1. The sequence must be approved (C6); paused and draft sequences wait.
2. The mailbox must be active and switched on for outreach.
3. The sending window must be open (10:00-17:00 PKT on working days, holidays skipped);
   otherwise the step moves to the next opening.
4. The contact must still be reachable: not do-not-contact, not bounced, not suppressed by
   address or domain. Otherwise the enrolment stops.
5. The mailbox's daily limit (default 40, counted in PKT days over sent and simulated
   messages) and the minimum gap between two sends (plus random jitter) are respected.
6. The step is rendered; an AI first line is added when the sequence asks for one (not for
   confidential accounts); the unsubscribe footer and List-Unsubscribe headers are added.
7. If OUTREACH_SENDING_ENABLED is false the message is stored as "simulated" and nothing is
   sent. Otherwise it goes out over SMTP with TLS verified, the password read from the
   environment variable named by the mailbox.
"""

import logging
import os
import random
import smtplib
import ssl
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.llm_service import LLMService
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError
from app.models.accounts import Account, Contact, ProductLead
from app.models.core import User
from app.models.kb import KBItem
from app.models.mail import Mailbox
from app.models.outreach import Enrollment, OutreachMessage, Sequence, SequenceStep
from app.services import kb_service, outreach_service, settings_service

log = logging.getLogger(__name__)

MAX_FAILURES = 3
# Spacing between sends only (not security): a plain PRNG is fine here.
rng = random.Random()  # noqa: S311


def _smtp_send_default(box: Mailbox, msg: EmailMessage) -> None:
    password = os.environ.get(box.secret_ref)
    if not password:
        raise AppError(f"Environment variable {box.secret_ref} is not set", code="no_secret")
    if not box.smtp_host:
        raise AppError("The mailbox has no SMTP host", code="validation_error")
    context = ssl.create_default_context()  # certificates and host names are verified
    if box.smtp_port == 465:
        with smtplib.SMTP_SSL(box.smtp_host, box.smtp_port, context=context, timeout=30) as s:
            s.login(box.username, password)
            s.send_message(msg)
        return
    with smtplib.SMTP(box.smtp_host, box.smtp_port, timeout=30) as s:
        s.starttls(context=context)
        s.login(box.username, password)
        s.send_message(msg)


# Replaced in tests with a fake SMTP server; tests never send real e-mail.
smtp_send: Callable[[Mailbox, EmailMessage], None] = _smtp_send_default


def sent_today(db: Session, box: Mailbox, now: datetime, w: outreach_service.Window) -> int:
    return int(
        db.scalar(
            select(func.count(OutreachMessage.id)).where(
                OutreachMessage.mailbox_id == box.id,
                OutreachMessage.direction == "out",
                OutreachMessage.status.in_(("sent", "simulated")),
                OutreachMessage.sent_at >= w.day_start(now),
            )
        )
        or 0
    )


def _personal_line(
    db: Session, seq: Sequence, enr: Enrollment, contact: Contact, step: SequenceStep, llm: Any
) -> str:
    """AI first line, made once per enrolment and reused by later steps."""
    if enr.first_line is not None:
        return enr.first_line
    uses = "first_line" in (step.subject_template + step.body_template)
    cfg = settings_service.get(db, "outreach")
    account = db.get(Account, contact.account_id) if contact.account_id else None
    if not (uses and seq.personalize and cfg.get("personalize_with_ai", True)):
        return ""
    if account is not None and account.confidential:
        enr.first_line = ""  # confidential accounts are not sent to the AI
        return ""
    product = db.get(KBItem, seq.product_kb_id) if seq.product_kb_id else None
    lead = db.get(ProductLead, enr.product_lead_id) if enr.product_lead_id else None
    lead_text = "\n".join(
        x
        for x in [
            f"Company: {account.name}" if account else "",
            f"City: {account.city}" if account and account.city else "",
            f"Website: {account.website}" if account and account.website else "",
            f"Contact role: {contact.designation}" if contact.designation else "",
            "Website summary: " + str((lead.enrichment or {}).get("description") or "")[:600]
            if lead and lead.enrichment
            else "",
            f"Signal note: {lead.notes}" if lead and lead.notes else "",
        ]
        if x
    )
    try:
        run = (llm or LLMService(db)).run(
            "outreach_personalize",
            {
                "product": product.title if product else "",
                "product_summary": (product.body or "")[:1500] if product else "",
                "lead": lead_text or "(no details)",
                "subject": step.subject_template,
            },
            data_level="internal",
            known_names=kb_service.known_names(db),
            entity_type="enrollment",
            entity_id=enr.id,
        )
    except Exception as exc:  # AI is optional here: the step goes out without the line
        log.info("outreach_personalize_failed", extra={"error": str(exc)[:200]})
        return ""
    line = ""
    if run.status == "ok" and run.output:
        line = str(run.output.get("first_line") or "").strip()
    enr.first_line = line
    return line


def build_message(
    db: Session,
    seq: Sequence,
    step: SequenceStep,
    enr: Enrollment,
    contact: Contact,
    box: Mailbox,
    first_line: str,
) -> EmailMessage:
    ctx = outreach_service.context_for(db, seq, contact, box)
    ctx["first_line"] = first_line
    subject = outreach_service.render(step.subject_template, ctx)
    body = outreach_service.render(step.body_template, ctx)
    body += "\n\n" + outreach_service.footer(db, ctx["product"], enr.unsubscribe_token)
    msg = EmailMessage()
    msg["From"] = formataddr((ctx["sender_name"], box.email)) if ctx["sender_name"] else box.email
    msg["To"] = contact.email
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=box.email.rsplit("@", 1)[-1])
    url = outreach_service.unsubscribe_url(enr.unsubscribe_token)
    msg["List-Unsubscribe"] = f"<{url}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    previous = db.scalar(
        select(OutreachMessage.message_id)
        .where(
            OutreachMessage.enrollment_id == enr.id,
            OutreachMessage.direction == "out",
            OutreachMessage.message_id.is_not(None),
        )
        .order_by(OutreachMessage.created_at.desc())
        .limit(1)
    )
    if previous:  # follow-ups stay in the same thread
        msg["In-Reply-To"] = previous
        msg["References"] = previous
    msg.set_content(body)
    return msg


def _schedule_next(
    db: Session, enr: Enrollment, all_steps: list[SequenceStep], now: datetime, w: Any
) -> None:
    if enr.current_step >= len(all_steps):
        enr.status = "completed"
        enr.next_send_at = None
        return
    nxt = all_steps[enr.current_step]
    hours = int(settings_service.get(db, "outreach").get("step_jitter_hours", 3) or 0)
    jitter = timedelta(minutes=rng.randint(0, hours * 60)) if hours else timedelta(0)
    enr.next_send_at = w.next_open(now + timedelta(days=nxt.delay_days) + jitter)


def run_due(db: Session, now: datetime | None = None, llm: Any = None) -> dict[str, int]:
    now = now or utcnow()
    cfg = settings_service.get(db, "outreach")
    w = outreach_service.window(db)
    sending = get_settings().outreach_sending_enabled
    result = {"processed": 0, "sent": 0, "simulated": 0, "failed": 0, "stopped": 0, "waiting": 0}
    if not w.is_open(now):
        return result
    due = list(
        db.scalars(
            select(Enrollment)
            .join(Sequence, Sequence.id == Enrollment.sequence_id)
            .where(
                Enrollment.status == "active",
                Enrollment.next_send_at <= now,
                Sequence.status == "approved",  # C6: nothing goes out before approval
            )
            .order_by(Enrollment.next_send_at)
            .limit(int(cfg.get("max_per_run", 50)))
        )
    )
    gap = int(cfg.get("min_gap_minutes", 4) or 0)
    jitter = int(cfg.get("max_jitter_minutes", 0) or 0)
    used: dict[uuid.UUID, int] = {}
    next_free: dict[uuid.UUID, datetime] = {}
    steps_cache: dict[uuid.UUID, list[SequenceStep]] = {}
    for enr in due:
        result["processed"] += 1
        box = db.get(Mailbox, enr.mailbox_id)
        if box is None or not box.is_active or not box.use_for_outreach:
            result["waiting"] += 1
            continue
        contact = db.get(Contact, enr.contact_id)
        reason = None
        if contact is None or contact.deleted_at is not None or not contact.email:
            reason = "no e-mail address"
        elif contact.do_not_contact:
            reason = "marked do-not-contact"
        elif contact.email_bounced_at is not None:
            reason = "address bounced"
        elif sup := outreach_service.suppression_reason(db, contact.email):
            reason = f"on the suppression list ({sup})"
        if reason:
            outreach_service.stop(enr, "stopped", reason)
            db.commit()
            result["stopped"] += 1
            continue
        assert contact is not None and contact.email
        if box.id not in used:
            used[box.id] = sent_today(db, box, now, w)
            free = box.last_sent_at + timedelta(minutes=gap) if box.last_sent_at and gap else now
            next_free[box.id] = free
        if used[box.id] >= (box.daily_limit or 40):
            # Daily limit reached: try again at the next opening (tomorrow).
            enr.next_send_at = w.next_open(w.day_start(now) + timedelta(days=1))
            db.commit()
            result["waiting"] += 1
            continue
        if next_free[box.id] > now:
            result["waiting"] += 1  # minimum gap between two sends from this mailbox
            continue
        seq = db.get(Sequence, enr.sequence_id)
        assert seq is not None
        if seq.id not in steps_cache:
            steps_cache[seq.id] = outreach_service.steps(db, seq)
        all_steps = steps_cache[seq.id]
        if enr.current_step >= len(all_steps):
            enr.status, enr.next_send_at = "completed", None
            db.commit()
            continue
        step = all_steps[enr.current_step]
        first_line = _personal_line(db, seq, enr, contact, step, llm)
        msg = build_message(db, seq, step, enr, contact, box, first_line)
        record = OutreachMessage(
            enrollment_id=enr.id,
            contact_id=contact.id,
            mailbox_id=box.id,
            direction="out",
            step_no=step.step_no,
            to_email=contact.email,
            from_email=box.email,
            subject=str(msg["Subject"])[:500],
            body=msg.get_content(),
            message_id=str(msg["Message-ID"]),
            in_reply_to=str(msg["In-Reply-To"]) if msg["In-Reply-To"] else None,
            sent_at=now,
            details={"first_line": bool(first_line)},
        )
        if not sending:
            record.status = "simulated"  # OUTREACH_SENDING_ENABLED=false: nothing is sent
        else:
            try:
                smtp_send(box, msg)
                record.status = "sent"
            except (OSError, smtplib.SMTPException, AppError) as exc:
                record.status = "failed"
                record.error = f"{type(exc).__name__}: {exc}"[:2000]
        db.add(record)
        db.flush()
        if record.status == "failed":
            # Counts this attempt too (flushed above).
            failures = int(
                db.scalar(
                    select(func.count(OutreachMessage.id)).where(
                        OutreachMessage.enrollment_id == enr.id,
                        OutreachMessage.status == "failed",
                    )
                )
                or 0
            )
            if failures >= MAX_FAILURES:
                outreach_service.stop(enr, "stopped", f"sending failed {failures} times")
            else:
                enr.next_send_at = w.next_open(now + timedelta(hours=1))
            db.commit()
            result["failed"] += 1
            continue
        enr.current_step += 1
        _schedule_next(db, enr, all_steps, now, w)
        box.last_sent_at = now
        used[box.id] += 1
        box.sent_today = used[box.id]
        extra = rng.randint(0, jitter) if jitter else 0
        next_free[box.id] = now + timedelta(minutes=gap + extra) if (gap or extra) else now
        if enr.product_lead_id:
            lead = db.get(ProductLead, enr.product_lead_id)
            if lead is not None and lead.status in ("new", "qualified"):
                lead.status = "contacted"
        db.commit()
        result[record.status] += 1
    return result


def owner_of(db: Session, seq: Sequence) -> User | None:
    return db.get(User, seq.owner_id) if seq.owner_id else None
