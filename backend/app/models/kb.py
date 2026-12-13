"""Knowledge base tables (BRD Section 8 'Knowledge base', KB-01..KB-08)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, MainEntityMixin

EMBEDDING_DIM = 768

KB_TYPES = ("capability", "product", "case_study", "company_doc", "text_block", "cv")


class KBItem(MainEntityMixin, Base):
    __tablename__ = "kb_items"

    type: Mapped[str] = mapped_column(String(30), index=True)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    # Sectors live in entity_sectors (SEC-04).
    technologies: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=list, server_default="{}"
    )
    keywords: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, server_default="{}")
    # Type-specific fields (product ICP, pricing notes, demo links; case-study problem/results...)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    is_nda: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("files.id", ondelete="SET NULL"))
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)
    # pending | ok | waiting_quota | failed  (KB-07 re-embed on change)
    embedding_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending"
    )
    content_hash: Mapped[str | None] = mapped_column(String(64))


class KBChunk(Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        # HNSW index for cosine similarity search (BRD Section 8).
        Index(
            "ix_kb_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    kb_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("kb_items.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))


class RateCard(Base):
    __tablename__ = "rate_card"

    role: Mapped[str] = mapped_column(String(120), unique=True)
    rate_pkr: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    rate_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    notes: Mapped[str | None] = mapped_column(Text)
