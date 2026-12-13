"""Product Lane outreach (PL-04..PL-06): sequences, steps, enrollments, messages, suppression.

Safety (C6, NFR-06): a sequence sends nothing until a Director or Admin approves it; any
change to its steps sends it back to draft. While OUTREACH_SENDING_ENABLED is false, due
steps are recorded as "simulated" and no e-mail leaves the server.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

SEQUENCE_STATUSES = ("draft", "approved", "paused")
ENROLLMENT_STATUSES = (
    "active",
    "replied",
    "stopped",
    "completed",
    "bounced",
    "unsubscribed",
)
MESSAGE_STATUSES = ("sent", "simulated", "failed", "received")
REPLY_CATEGORIES = (
    "interested",
    "not_now",
    "wrong_person",
    "unsubscribe",
    "out_of_office",
    "other",
)
SUPPRESSION_REASONS = ("unsubscribe", "bounce", "manual", "do_not_contact", "complaint")


class Sequence(Base):
    __tablename__ = "sequences"

    name: Mapped[str] = mapped_column(String(200))
    product_kb_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("kb_items.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # AI first line per lead (outreach_personalize); the template is used as written if off.
    personalize: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class SequenceStep(Base):
    __tablename__ = "sequence_steps"
    __table_args__ = (Index("uq_sequence_steps_no", "sequence_id", "step_no", unique=True),)

    sequence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sequences.id", ondelete="CASCADE"), index=True
    )
    step_no: Mapped[int] = mapped_column(Integer)
    delay_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    subject_template: Mapped[str] = mapped_column(String(300))
    body_template: Mapped[str] = mapped_column(Text)


class Enrollment(Base):
    __tablename__ = "enrollments"
    __table_args__ = (Index("ix_enrollments_due", "status", "next_send_at"),)

    sequence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sequences.id", ondelete="CASCADE"), index=True
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    product_lead_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("product_leads.id", ondelete="SET NULL"), index=True
    )
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True
    )
    # Number of steps already sent (0 = none yet).
    current_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    next_send_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stop_reason: Mapped[str | None] = mapped_column(Text)
    unsubscribe_token: Mapped[str] = mapped_column(String(64), unique=True)
    first_line: Mapped[str | None] = mapped_column(Text)


class OutreachMessage(Base):
    """BRD table `messages`: every outreach e-mail sent (or simulated) and every reply."""

    __tablename__ = "messages"

    enrollment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("enrollments.id", ondelete="SET NULL"), index=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    mailbox_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="SET NULL"), index=True
    )
    direction: Mapped[str] = mapped_column(String(3))  # out / in
    step_no: Mapped[int | None] = mapped_column(Integer)
    to_email: Mapped[str | None] = mapped_column(String(320))
    from_email: Mapped[str | None] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500), default="", server_default="")
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    message_id: Mapped[str | None] = mapped_column(String(500), unique=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20))
    error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Replies (PL-05)
    is_bounce: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    reply_category: Mapped[str | None] = mapped_column(String(20), index=True)
    reply_confidence: Mapped[float | None] = mapped_column()
    suggested_reply: Mapped[str | None] = mapped_column(Text)
    ai_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    ai_error: Mapped[str | None] = mapped_column(Text)
    category_set_by: Mapped[str | None] = mapped_column(String(10))  # ai / user
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("opportunities.id", ondelete="SET NULL")
    )
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class Suppression(Base):
    """BRD table `suppression_list` (PL-06): an e-mail address or a whole domain."""

    __tablename__ = "suppression_list"

    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    domain: Mapped[str | None] = mapped_column(String(253), unique=True)
    reason: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
