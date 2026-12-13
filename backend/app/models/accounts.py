"""Account Map tables (BRD Section 8 'Account Map', AM-01..AM-11)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, MainEntityMixin

ACCOUNT_STATUSES = ("prospect", "active_client", "past_client", "partner", "inactive")
TIERS = ("A", "B", "C")
BUYING_ROLES = ("decision_maker", "influencer", "user", "gatekeeper")
CONSENT_STATUSES = ("unknown", "business_contact", "opted_in", "opted_out")
INTERACTION_TYPES = ("email", "call", "meeting", "event", "note", "signal")
# Phase 2b (M9) adds hiring, website, growth, directory and manual signals (D-76).
SIGNAL_TYPES = (
    "tender",
    "regulatory",
    "inquiry",
    "news",
    "hiring",
    "website",
    "growth",
    "directory",
    "manual",
)
OPPORTUNITY_STAGES = (
    "lead",
    "discovery_call",
    "nda_signed",
    "proposal",
    "negotiation",
    "won",
    "lost",
)
OPEN_STAGES = ("lead", "discovery_call", "nda_signed", "proposal", "negotiation")
OPPORTUNITY_SOURCES = (
    "inbound",
    "tender",
    "regulatory",
    "signal",
    "referral",
    "outreach",
    "event",
)
TASK_PRIORITIES = ("low", "normal", "high")
TASK_STATUSES = ("open", "done", "cancelled")


class Account(MainEntityMixin, Base):
    __tablename__ = "accounts"

    name: Mapped[str] = mapped_column(String(300))
    # Lower-case name without punctuation or common prefixes: used to find the same agency.
    normalized_name: Mapped[str] = mapped_column(String(300), unique=True)
    # From the managed list (SEC-03); replaces the Phase 1 enum.
    account_type_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("account_types.id", ondelete="SET NULL"), index=True
    )
    regulator: Mapped[str | None] = mapped_column(String(60))
    city: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str] = mapped_column(String(80), default="Pakistan", server_default="Pakistan")
    website: Mapped[str | None] = mapped_column(String(300))
    tier: Mapped[str | None] = mapped_column(String(1))  # A / B / C
    status: Mapped[str] = mapped_column(String(30), default="prospect", server_default="prospect")
    warmth_score: Mapped[int | None] = mapped_column(Integer)
    next_best_action: Mapped[str | None] = mapped_column(Text)
    next_best_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parent_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )
    # tender_agency | csv_import | regulator_list | manual
    origin: Mapped[str] = mapped_column(String(30), default="manual", server_default="manual")
    # Section 7 data privacy: AI features are off for confidential records.
    confidential: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    notes: Mapped[str | None] = mapped_column(Text)
    # Set when this account was merged into another (AM-10); the account is also soft-deleted.
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )
    # Website checker (SG-03): the latest result and when it ran.
    website_check: Mapped[dict | None] = mapped_column(JSONB)
    website_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Private-sector signal types handled by the Signals inbox (M9, SG-02, SG-07).
M9_SIGNAL_TYPES = ("hiring", "website", "growth", "directory", "news", "manual")
SIGNAL_STATUSES = ("new", "actioned", "dismissed")
SIGNAL_AI_STATUSES = (
    "pending",
    "done",
    "filtered_out",
    "needs_review",
    "waiting_quota",
    "ai_unavailable",
    "failed",
)


class Signal(Base):
    __tablename__ = "signals"

    # Null until a person or the AI links the signal to a company (SG-05).
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    signal_type: Mapped[str] = mapped_column(String(30), index=True)
    ref_type: Mapped[str | None] = mapped_column(String(40))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[int | None] = mapped_column(Integer)
    # --- M9 Private-Sector Signals (BRD Section 8, added in Phase 2b) ---
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), index=True
    )
    origin: Mapped[str] = mapped_column(String(30), default="system", server_default="system")
    title: Mapped[str | None] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(String(1000))
    raw_text: Mapped[str] = mapped_column(Text, default="", server_default="")
    company_name: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(120))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    likely_need: Mapped[str | None] = mapped_column(String(200))
    opportunity_score: Mapped[int | None] = mapped_column(Integer, index=True)
    reason: Mapped[str | None] = mapped_column(Text)
    opening_line: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new", index=True)
    dismiss_reason: Mapped[str | None] = mapped_column(Text)
    actioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actioned_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("opportunities.id", ondelete="SET NULL")
    )
    ai_status: Mapped[str] = mapped_column(
        String(20), default="done", server_default="done", index=True
    )
    ai_error: Mapped[str | None] = mapped_column(Text)
    ai_details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Same item from the same source twice is stored once (hash of source and URL or text).
    dedupe_hash: Mapped[str | None] = mapped_column(String(64), unique=True)


class ProductLead(Base):
    """A company on a product's lead list (Product Lane, BRD Section 8). Phase 2b only fills
    it from the Signals inbox (SG-06); lists, sequences and outreach come with Product Lane."""

    __tablename__ = "product_leads"
    __table_args__ = (
        Index("uq_product_leads_product_account", "product_kb_id", "account_id", unique=True),
    )

    product_kb_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("kb_items.id", ondelete="SET NULL"), index=True
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    fit_score: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")
    signal_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("signals.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(Text)
    # Phase 4 (PL-02, PL-03, PL-07)
    source: Mapped[str] = mapped_column(String(20), default="manual", server_default="manual")
    enrichment: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    demo_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    demo_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )


class Contact(MainEntityMixin, Base):
    __tablename__ = "contacts"

    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    designation: Mapped[str | None] = mapped_column(String(200))
    buying_role: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(320), index=True)  # stored lower-case
    phone: Mapped[str | None] = mapped_column(String(60))
    # NFR-04: where the data came from (for example "csv import: banks.csv", "business card").
    data_source: Mapped[str] = mapped_column(String(200))
    consent_status: Mapped[str] = mapped_column(
        String(20), default="business_contact", server_default="business_contact"
    )
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # NFR-06: a bounce marks the contact's address.
    email_bounced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )


class Interaction(Base):
    __tablename__ = "interactions"
    __table_args__ = (Index("ix_interactions_account_occurred", "account_id", "occurred_at"),)

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    type: Mapped[str] = mapped_column(String(20))
    direction: Mapped[str | None] = mapped_column(String(10))  # in | out
    subject: Mapped[str | None] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # E-mail Message-ID: the same e-mail seen in two mailboxes is logged once (AM-09).
    external_message_id: Mapped[str | None] = mapped_column(String(500), index=True)
    mailbox_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="SET NULL")
    )


class Opportunity(MainEntityMixin, Base):
    __tablename__ = "opportunities"

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    primary_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(300))
    stage: Mapped[str] = mapped_column(
        String(20), default="lead", server_default="lead", index=True
    )
    value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    currency: Mapped[str] = mapped_column(String(3), default="PKR", server_default="PKR")
    probability: Mapped[int | None] = mapped_column(Integer)
    expected_close: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str | None] = mapped_column(String(20), index=True)
    products: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, server_default="{}")
    lost_reason: Mapped[str | None] = mapped_column(Text)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # Kanban order
    confidential: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # The tender or regulatory item it came from, if any.
    ref_type: Mapped[str | None] = mapped_column(String(40))
    ref_id: Mapped[uuid.UUID | None] = mapped_column()


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_entity", "entity_type", "entity_id"),)

    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    priority: Mapped[str] = mapped_column(String(10), default="normal", server_default="normal")
    status: Mapped[str] = mapped_column(
        String(10), default="open", server_default="open", index=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # account | contact | opportunity | tender | regulatory_item
    entity_type: Mapped[str | None] = mapped_column(String(30))
    entity_id: Mapped[uuid.UUID | None] = mapped_column()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
