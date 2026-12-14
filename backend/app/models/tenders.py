"""Tender Radar tables (BRD Section 8 'Tender Radar', TR-01..TR-14)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, MainEntityMixin

STAGES = (
    "new",
    "reviewing",
    "go_no_go",
    "preparing",
    "submitted",
    "won",
    "lost",
    "cancelled",
    "not_pursued",
)
# Stages in which the team is working on a tender: deadline reminders and corrigendum alerts.
TRACKED_STAGES = ("reviewing", "go_no_go", "preparing")
CLOSED_STAGES = ("submitted", "won", "lost", "cancelled", "not_pursued")

# pending: waiting for the AI pipeline | filtered_out: failed the free keyword pre-filter
# done | needs_review | waiting_quota | ai_unavailable (no key) | failed
AI_STATUSES = (
    "pending",
    "filtered_out",
    "done",
    "needs_review",
    "waiting_quota",
    "ai_unavailable",
    "failed",
)


class Tender(MainEntityMixin, Base):
    __tablename__ = "tenders"

    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), index=True
    )
    external_ref: Mapped[str | None] = mapped_column(String(120))
    # TR-02: sha256 of source + reference number, or of title + agency + closing date.
    dedupe_hash: Mapped[str] = mapped_column(String(64), unique=True)
    url: Mapped[str | None] = mapped_column(String(1000))
    title: Mapped[str] = mapped_column(String(1000))
    agency_name: Mapped[str | None] = mapped_column(String(500))
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL"), index=True
    )
    reference_no: Mapped[str | None] = mapped_column(String(200))  # the agency's own number
    # Sectors live in entity_sectors (SEC-04).
    category: Mapped[str | None] = mapped_column(String(200))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    opening_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tender_fee: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    bid_security: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    # A bid security given as a percentage or rule, e.g. "2% of bid amount" (no fixed amount).
    bid_security_note: Mapped[str | None] = mapped_column(String(300))
    currency: Mapped[str] = mapped_column(String(3), default="PKR", server_default="PKR")
    method: Mapped[str | None] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(300))
    contact: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    eligibility: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    required_docs: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    description: Mapped[str | None] = mapped_column(Text)
    raw_text: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Fields as last seen on the source, to detect corrigenda (TR-11).
    source_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )

    # AI results (TR-04, TR-05). ai_fields lists the fields filled by AI ("AI" badge);
    # corrected_fields those a person changed afterwards (Section 7, rule 12).
    ai_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    ai_error: Mapped[str | None] = mapped_column(Text)
    ai_fields: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    corrected_fields: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    is_it_related: Mapped[bool | None] = mapped_column(Boolean, index=True)
    filter_reason: Mapped[str | None] = mapped_column(Text)
    score: Mapped[int | None] = mapped_column(Integer, index=True)
    score_reason: Mapped[str | None] = mapped_column(Text)
    # matched_capabilities (chunk ids), risks, confidence, category from tender_score
    score_details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Pipeline and Go/No-Go (TR-07, TR-08)
    stage: Mapped[str] = mapped_column(String(20), default="new", server_default="new", index=True)
    go_no_go: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # idle | pending | done | needs_review | waiting_quota | ai_unavailable | failed
    go_no_go_status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")
    decision: Mapped[str | None] = mapped_column(String(10))  # go | no_go
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # manual | <adapter key>
    origin: Mapped[str] = mapped_column(String(100), default="manual", server_default="manual")


class TenderFile(Base):
    __tablename__ = "tender_files"

    tender_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))  # advert | document | corrigendum | bid_pack
    source_url: Mapped[str | None] = mapped_column(String(1000))


class TenderChecklistItem(Base):
    __tablename__ = "tender_checklist_items"

    tender_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    item: Mapped[str] = mapped_column(String(500))
    required: Mapped[bool] = mapped_column(Boolean, default=True)
    kb_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("kb_items.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        String(20), default="missing"
    )  # missing|ready|not_applicable
    notes: Mapped[str | None] = mapped_column(Text)


class TenderEvent(Base):
    __tablename__ = "tender_events"

    tender_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    # stage_change | corrigendum | reminder | award | decision | created | ai
    type: Mapped[str] = mapped_column(String(30))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class TenderAward(Base):
    __tablename__ = "tender_awards"
    __table_args__ = (UniqueConstraint("tender_id", name="uq_tender_awards_tender"),)

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id", ondelete="CASCADE"))
    winner_name: Mapped[str] = mapped_column(String(300))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="PKR")
    awarded_at: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
