"""Sector configuration (BRD Section 6.10.2, SEC-01..SEC-04). No sector is hard-coded: sectors,
their owners and account types are rows an Admin edits."""

import uuid

from sqlalchemy import Boolean, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

# Entities that carry sectors through `entity_sectors` (SEC-04). Phase 2b adds "signal".
SECTOR_ENTITIES = (
    "tender",
    "regulatory_item",
    "account",
    "opportunity",
    "kb_item",
    "source",
    "signal",
)
# ai: suggested by AI extraction | keyword: matched a sector keyword | source: inherited from the
# regulatory source's tags (RW-07) | user: set or confirmed by a person.
SECTOR_SOURCES = ("ai", "keyword", "source", "user")


class Sector(Base):
    __tablename__ = "sectors"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    # Never changes after creation: prompts, filters and imports use it (D-82).
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    keywords: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, server_default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class SectorOwner(Base):
    __tablename__ = "sector_owners"
    __table_args__ = (UniqueConstraint("sector_id", "user_id", name="uq_sector_owner"),)

    sector_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sectors.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


class AccountType(Base):
    __tablename__ = "account_types"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class EntitySector(Base):
    __tablename__ = "entity_sectors"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", "sector_id", name="uq_entity_sector"),
        Index("ix_entity_sectors_entity", "entity_type", "entity_id"),
    )

    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[uuid.UUID] = mapped_column()
    sector_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sectors.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(10), default="user", server_default="user")
