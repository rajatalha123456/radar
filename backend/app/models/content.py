"""Content Studio (CS-01..CS-03). Drafts only: nothing is ever posted by the system."""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

CONTENT_TYPES = ("linkedin", "newsletter", "advisory")
CONTENT_SOURCES = ("regulatory", "case_study", "product", "manual")
CONTENT_STATUSES = ("idea", "draft", "approved", "published")


class ContentItem(Base):
    __tablename__ = "content_items"

    type: Mapped[str] = mapped_column(String(20), index=True)
    source_type: Mapped[str] = mapped_column(String(20), default="manual", server_default="manual")
    source_id: Mapped[uuid.UUID | None] = mapped_column()
    title: Mapped[str] = mapped_column(String(300))
    brief: Mapped[str | None] = mapped_column(Text)  # the idea or angle, by a person
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="idea", server_default="idea", index=True
    )
    planned_for: Mapped[date | None] = mapped_column(Date, index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_url: Mapped[str | None] = mapped_column(String(1000))
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    ai_error: Mapped[str | None] = mapped_column(Text)
