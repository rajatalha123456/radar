"""Mailboxes (BRD Section 8 'Product Lane and Content'), created in Phase 2 for e-mail logging
(AM-09). Passwords are never stored: `secret_ref` names the environment variable (NFR-02)."""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Mailbox(Base):
    __tablename__ = "mailboxes"

    email: Mapped[str] = mapped_column(String(320), unique=True)
    imap_host: Mapped[str | None] = mapped_column(String(200))
    imap_port: Mapped[int] = mapped_column(Integer, default=993, server_default="993")
    smtp_host: Mapped[str | None] = mapped_column(String(200))
    smtp_port: Mapped[int] = mapped_column(Integer, default=587, server_default="587")
    username: Mapped[str] = mapped_column(String(320))
    # Name of the environment variable holding the password, e.g. MAILBOX_INFO_PASSWORD.
    secret_ref: Mapped[str] = mapped_column(String(100))
    folders: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=lambda: ["INBOX"], server_default="{INBOX}"
    )
    daily_limit: Mapped[int] = mapped_column(Integer, default=40, server_default="40")
    sent_today: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Logging (AM-09) is per mailbox: personal mailboxes are logged only if their owner agrees.
    log_emails: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # "log": e-mails with known contacts go on the timeline (AM-09). "inquiries": the info@
    # mailbox; every new message from outside also becomes an inquiry (AA-01).
    purpose: Mapped[str] = mapped_column(String(20), default="log", server_default="log")
    # Product Lane (PL-04): only mailboxes switched on here send sequences; their replies
    # and bounces are read over IMAP (PL-05).
    use_for_outreach: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # {"INBOX": {"uidvalidity": 1, "last_uid": 42}}
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
