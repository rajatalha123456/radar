"""Regulatory Watch, sectors, account types and mailboxes API schemas."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class Deadline(BaseModel):
    date: date
    description: str = Field(default="", max_length=300)


class RegulatoryListOut(ORMModel):
    id: uuid.UUID
    regulator: str
    ref_no: str | None
    title: str
    url: str | None
    published_at: datetime | None
    summary: str | None
    affected_entity_types: list[str]
    opportunity_score: int | None
    ai_status: str
    status: str
    sectors: list[str] = []
    deadlines: list[dict[str, Any]]
    created_at: datetime


class ImpactOut(BaseModel):
    account_id: uuid.UUID
    account_name: str
    owner_id: uuid.UUID | None
    task_id: uuid.UUID | None
    task_status: str | None
    matched_by: str


class RegulatoryOut(RegulatoryListOut):
    source_id: uuid.UUID | None
    file_id: uuid.UUID | None
    raw_text: str
    matched_kb_ids: list[str]
    ai_details: dict[str, Any]
    ai_error: str | None
    ai_fields: list[str]
    corrected_fields: list[str]
    advisory_draft: str | None
    linkedin_draft: str | None
    linked_at: datetime | None
    tasks_created_at: datetime | None
    origin: str
    sector_tags: list[dict[str, str]] = []
    impacts: list[ImpactOut] = []


class RegulatoryCreate(BaseModel):
    """A notice added by hand (e.g. received by e-mail); it goes through the same AI step."""

    regulator: str = Field(min_length=2, max_length=60)
    title: str = Field(min_length=3, max_length=1000)
    ref_no: str | None = Field(default=None, max_length=200)
    url: str | None = Field(default=None, max_length=1000)
    published_at: datetime | None = None
    text: str = Field(default="", max_length=200000)
    sectors: list[str] = []
    file_id: uuid.UUID | None = None


class RegulatoryUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=1000)
    ref_no: str | None = None
    regulator: str | None = Field(default=None, min_length=2, max_length=60)
    summary: str | None = None
    published_at: datetime | None = None
    status: Literal["new", "reviewed", "actioned", "dismissed"] | None = None
    advisory_draft: str | None = None
    linkedin_draft: str | None = None
    deadlines: list[Deadline] | None = None
    opportunity_score: int | None = Field(default=None, ge=0, le=100)
    affected_entity_types: list[str] | None = None
    sectors: list[str] | None = None


class LinkAccount(BaseModel):
    account_id: uuid.UUID


class CalendarEntry(BaseModel):
    date: date
    description: str
    item_id: uuid.UUID
    regulator: str
    title: str
    opportunity_score: int | None


# ------------------------------------------------------------------ sectors (SEC-01..03)
class SectorOut(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    keywords: list[str]
    is_active: bool
    owner_ids: list[uuid.UUID] = []


class SectorCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    keywords: list[str] = []
    is_active: bool = True


class SectorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    keywords: list[str] | None = None
    is_active: bool | None = None


class OwnerIn(BaseModel):
    user_id: uuid.UUID


class OwnerOut(ORMModel):
    id: uuid.UUID
    name: str
    email: str


class AccountTypeOut(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    is_active: bool
    account_count: int = 0


class AccountTypeCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str | None = Field(default=None, max_length=80)
    is_active: bool = True


class AccountTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    is_active: bool | None = None


# ------------------------------------------------------------------ mailboxes (AM-09)
class MailboxOut(ORMModel):
    id: uuid.UUID
    email: str
    imap_host: str | None
    imap_port: int
    smtp_host: str | None
    smtp_port: int
    username: str
    secret_ref: str
    folders: list[str]
    daily_limit: int
    is_active: bool
    log_emails: bool
    purpose: str = "log"
    use_for_outreach: bool = False
    last_sent_at: datetime | None = None
    last_polled_at: datetime | None
    last_error: str | None
    password_set: bool = False


class MailboxCreate(BaseModel):
    email: str = Field(min_length=5, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    imap_host: str | None = Field(default=None, max_length=200)
    imap_port: int = Field(default=993, ge=1, le=65535)
    smtp_host: str | None = Field(default=None, max_length=200)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=320)
    secret_ref: str = Field(min_length=3, max_length=100)
    folders: list[str] = ["INBOX"]
    daily_limit: int = Field(default=40, ge=0, le=2000)
    is_active: bool = True
    log_emails: bool = True
    purpose: Literal["log", "inquiries"] = "log"
    use_for_outreach: bool = False


class MailboxUpdate(BaseModel):
    imap_host: str | None = None
    imap_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_host: str | None = None
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = None
    secret_ref: str | None = None
    folders: list[str] | None = None
    daily_limit: int | None = Field(default=None, ge=0, le=2000)
    is_active: bool | None = None
    log_emails: bool | None = None
    purpose: Literal["log", "inquiries"] | None = None
    use_for_outreach: bool | None = None
