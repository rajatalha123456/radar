"""Regulatory Watch tables (BRD Section 8 'Regulatory Watch', RW-01..RW-07, RW-09)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, MainEntityMixin

REG_STATUSES = ("new", "reviewed", "actioned", "dismissed")
# pending | done | needs_review | waiting_quota | ai_unavailable | failed (as for tenders)
REG_AI_STATUSES = ("pending", "done", "needs_review", "waiting_quota", "ai_unavailable", "failed")


class RegulatoryItem(MainEntityMixin, Base):
    __tablename__ = "regulatory_items"

    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), index=True
    )
    regulator: Mapped[str] = mapped_column(String(60), index=True)
    ref_no: Mapped[str | None] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(1000))
    url: Mapped[str | None] = mapped_column(String(1000))
    # sha256 of source + url (or source + ref + title): the same notice is stored once (RW-02).
    dedupe_hash: Mapped[str] = mapped_column(String(64), unique=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("files.id", ondelete="SET NULL"))
    raw_text: Mapped[str] = mapped_column(Text, default="", server_default="")

    # AI summary (RW-03, RW-09); account-type slugs come from the managed list.
    summary: Mapped[str | None] = mapped_column(Text)
    affected_entity_types: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=list, server_default="{}"
    )
    # [{"date": "YYYY-MM-DD", "description": "..."}]  (RW-06 calendar)
    deadlines: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    opportunity_score: Mapped[int | None] = mapped_column(Integer, index=True)
    matched_kb_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=list, server_default="{}"
    )
    # reason, matching offers, what changed, dropped citations
    ai_details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    ai_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    ai_error: Mapped[str | None] = mapped_column(Text)
    ai_fields: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    corrected_fields: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    # RW-05 drafts for human review; nothing is sent from here.
    advisory_draft: Mapped[str | None] = mapped_column(Text)
    linkedin_draft: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new", index=True)
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tasks_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # manual | <adapter key> | sample
    origin: Mapped[str] = mapped_column(String(100), default="manual", server_default="manual")


class RegulatoryImpact(Base):
    __tablename__ = "regulatory_impacts"
    __table_args__ = (
        UniqueConstraint("regulatory_item_id", "account_id", name="uq_regulatory_impact"),
    )

    regulatory_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_items.id", ondelete="CASCADE"), index=True
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    # account_type | manual
    matched_by: Mapped[str] = mapped_column(
        String(20), default="account_type", server_default="account_type"
    )
