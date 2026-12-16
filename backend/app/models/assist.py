"""Architect Assist tables (BRD Section 8 'Architect Assist', AA-01..AA-08)."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

INQUIRY_CHANNELS = ("web_form", "email", "whatsapp_manual", "phone")
INQUIRY_STATUSES = ("new", "assigned", "contacted", "closed")
# Status of an AI step on a record: brief, transcript, call notes, proposal draft.
AI_STEP_STATUSES = (
    "none",
    "pending",
    "done",
    "needs_review",
    "waiting_quota",
    "ai_unavailable",
    "failed",
)
MEETING_TYPES = ("discovery", "follow_up")
NDA_STATUSES = ("draft", "sent", "signed")
PROPOSAL_STATUSES = ("draft", "in_review", "approved", "sent", "accepted", "rejected")
VERSION_STATUSES = ("draft", "in_review", "approved", "returned")


class Inquiry(Base):
    """One inbound request (AA-01): website form, info@ e-mail, or entered by hand."""

    __tablename__ = "inquiries"

    channel: Mapped[str] = mapped_column(String(20), index=True)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    name: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320), index=True)
    phone: Mapped[str | None] = mapped_column(String(60))
    company: Mapped[str | None] = mapped_column(String(300))
    website: Mapped[str | None] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text, default="", server_default="")
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL"), index=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("opportunities.id", ondelete="SET NULL"), index=True
    )
    assigned_architect_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    routing_reason: Mapped[str | None] = mapped_column(Text)
    # AA-02 research brief (account_brief output plus the website and interactions used).
    brief: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    brief_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    brief_error: Mapped[str | None] = mapped_column(Text)
    brief_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new", index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Speed to lead before Phase 6 (ENG-05): when someone at NovuLabs first contacted the lead.
    first_contact_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_contact_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Same form post or e-mail twice is stored once.
    dedupe_hash: Mapped[str | None] = mapped_column(String(64), unique=True)


class Meeting(Base):
    """A call with the client (AA-05): recording or pasted notes, transcript, structured notes."""

    __tablename__ = "meetings"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(20), default="discovery", server_default="discovery")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    held_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attendees: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    recording_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="SET NULL")
    )
    transcript: Mapped[str | None] = mapped_column(Text)
    transcript_status: Mapped[str] = mapped_column(
        String(20), default="none", server_default="none"
    )
    # Notes typed or pasted by the architect (instead of, or next to, a recording).
    pasted_notes: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    notes_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    ai_error: Mapped[str | None] = mapped_column(Text)


class Nda(Base):
    """An NDA generated from the DOCX template (AA-04)."""

    __tablename__ = "ndas"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("files.id", ondelete="SET NULL"))
    signed_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(10), default="draft", server_default="draft")
    # The values written into the template, kept so the document can be explained later.
    fields: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Proposal(Base):
    """One proposal per opportunity, with versions (AA-06, AA-07) and the SLA timer (AA-08)."""

    __tablename__ = "proposals"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), unique=True
    )
    title: Mapped[str] = mapped_column(String(300))
    current_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft", index=True
    )
    sla_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Business-day alerts already sent, e.g. [3, 4]; the breach alert is day 0.
    sla_alerts: Mapped[list[int]] = mapped_column(JSONB, default=list, server_default="[]")
    sla_breached: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProposalVersion(Base):
    __tablename__ = "proposal_versions"
    __table_args__ = (UniqueConstraint("proposal_id", "version", name="uq_proposal_version"),)

    proposal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    estimate: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    ai_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    ai_error: Mapped[str | None] = mapped_column(Text)
    docx_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="SET NULL")
    )
    pdf_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="SET NULL")
    )
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_comments: Mapped[str | None] = mapped_column(Text)


class Holiday(Base):
    """Pakistan public holidays, kept by the Admin; the SLA timer skips them (AA-08)."""

    __tablename__ = "holidays"

    date: Mapped[date] = mapped_column(Date, unique=True)
    name: Mapped[str] = mapped_column(String(200))
