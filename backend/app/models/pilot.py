"""Pilot support (docs/NEXT-STEPS.md): in-app feedback (ENG-03) and page views for the pilot
usage report (ENG-04)."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow

FEEDBACK_KINDS = ("problem", "suggestion")
FEEDBACK_STATUSES = ("new", "triaged", "fixed", "wont_fix")


class Feedback(Base):
    """A problem or suggestion a pilot user sent with the "Report a problem" button."""

    __tablename__ = "feedback"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20), default="problem", server_default="problem")
    page_url: Mapped[str] = mapped_column(String(500))
    text: Mapped[str] = mapped_column(Text)
    screenshot_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="SET NULL")
    )
    user_agent: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new", index=True)
    admin_note: Mapped[str | None] = mapped_column(Text)


class PageView(Base):
    """One screen opened by one user. `path` has record ids replaced by ':id' (the screen);
    `entity_id` keeps the id, so the report can count distinct tenders opened."""

    __tablename__ = "page_views"
    __table_args__ = (Index("ix_page_views_user_at", "user_id", "at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(String(300))
    entity_id: Mapped[uuid.UUID | None] = mapped_column()
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
