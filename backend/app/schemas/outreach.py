"""Schemas for Product Lane (PL-01..PL-07) and Content Studio (CS-01..CS-03)."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ReplyCategory = Literal[
    "interested", "not_now", "wrong_person", "unsubscribe", "out_of_office", "other"
]
DemoStatus = Literal["none", "booked", "held", "trial", "converted", "no_show", "lost"]
LeadStatus = Literal["new", "qualified", "contacted", "replied", "won", "lost", "dropped"]
ContentType = Literal["linkedin", "newsletter", "advisory"]
ContentSource = Literal["regulatory", "case_study", "product", "manual"]


# ------------------------------------------------------------------ products (PL-01)
class Icp(BaseModel):
    sectors: list[str] = Field(default_factory=list, max_length=50)
    account_types: list[str] = Field(default_factory=list, max_length=50)
    cities: list[str] = Field(default_factory=list, max_length=50)
    keywords: list[str] = Field(default_factory=list, max_length=50)
    notes: str = Field(default="", max_length=2000)


class ProductOut(BaseModel):
    id: uuid.UUID
    title: str
    summary: str
    sectors: list[str]
    icp: Icp
    lead_count: int


# ------------------------------------------------------------------ leads (PL-02, PL-03, PL-07)
class LeadCreate(BaseModel):
    product_kb_id: uuid.UUID
    account_id: uuid.UUID
    contact_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)


class LeadUpdate(BaseModel):
    status: LeadStatus | None = None
    contact_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)
    fit_score: int | None = Field(default=None, ge=0, le=100)


class DemoUpdate(BaseModel):
    status: DemoStatus
    note: str | None = Field(default=None, max_length=500)


class LeadContactIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str | None = Field(default=None, max_length=200)


class LeadOut(BaseModel):
    id: uuid.UUID
    product_kb_id: uuid.UUID | None
    product_title: str | None
    account_id: uuid.UUID
    account_name: str
    website: str | None
    contact_id: uuid.UUID | None
    contact_name: str | None
    contact_email: str | None
    fit_score: int | None
    status: str
    source: str
    notes: str | None
    enrichment: dict[str, Any] | None
    enriched_at: datetime | None
    demo_status: str
    demo_history: list[dict[str, Any]]
    enrollment_status: str | None
    created_at: datetime


# ------------------------------------------------------------------ sequences (PL-04)
class StepIn(BaseModel):
    delay_days: int = Field(default=0, ge=0, le=60)
    subject_template: str = Field(min_length=1, max_length=300)
    body_template: str = Field(min_length=1, max_length=10000)


class SequenceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    product_kb_id: uuid.UUID | None = None
    personalize: bool = True
    notes: str | None = Field(default=None, max_length=4000)
    steps: list[StepIn] = Field(default_factory=list, max_length=10)


class SequenceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    product_kb_id: uuid.UUID | None = None
    personalize: bool | None = None
    notes: str | None = Field(default=None, max_length=4000)
    steps: list[StepIn] | None = Field(default=None, max_length=10)


class StepOut(BaseModel):
    step_no: int
    delay_days: int
    subject_template: str
    body_template: str


class SequenceOut(BaseModel):
    id: uuid.UUID
    name: str
    product_kb_id: uuid.UUID | None
    product_title: str | None
    status: str
    personalize: bool
    notes: str | None
    owner_id: uuid.UUID | None
    owner_name: str | None
    submitted_at: datetime | None
    approved_by: uuid.UUID | None
    approved_by_name: str | None
    approved_at: datetime | None
    steps: list[StepOut]
    enrollment_counts: dict[str, int]
    messages_sent: int
    created_at: datetime


class EnrollIn(BaseModel):
    mailbox_id: uuid.UUID
    lead_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    contact_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)


class EnrollOut(BaseModel):
    enrolled: int
    skipped: list[dict[str, str]]


class PreviewStep(BaseModel):
    step_no: int
    delay_days: int
    subject: str
    body: str


class EnrollmentOut(BaseModel):
    id: uuid.UUID
    sequence_id: uuid.UUID
    contact_id: uuid.UUID
    contact_name: str
    contact_email: str | None
    account_name: str | None
    product_lead_id: uuid.UUID | None
    mailbox_id: uuid.UUID
    mailbox_email: str | None
    current_step: int
    status: str
    next_send_at: datetime | None
    stop_reason: str | None
    created_at: datetime


class OutreachMailbox(BaseModel):
    id: uuid.UUID
    email: str
    daily_limit: int
    sent_today: int
    has_imap: bool


class OutreachStatus(BaseModel):
    sending_enabled: bool
    window: dict[str, Any]
    mailboxes: list[OutreachMailbox]


# ------------------------------------------------------------------ messages (PL-05)
class MessageOut(BaseModel):
    id: uuid.UUID
    enrollment_id: uuid.UUID | None
    sequence_id: uuid.UUID | None
    sequence_name: str | None
    contact_id: uuid.UUID | None
    contact_name: str | None
    account_id: uuid.UUID | None
    account_name: str | None
    direction: str
    step_no: int | None
    to_email: str | None
    from_email: str | None
    subject: str
    body: str
    status: str
    error: str | None
    sent_at: datetime | None
    is_bounce: bool
    reply_category: str | None
    reply_confidence: float | None
    suggested_reply: str | None
    ai_status: str
    ai_error: str | None
    category_set_by: str | None
    opportunity_id: uuid.UUID | None


class MessageUpdate(BaseModel):
    reply_category: ReplyCategory


class ReplyIn(BaseModel):
    """A reply pasted by a person (e.g. it came to another inbox or by phone note)."""

    subject: str = Field(default="", max_length=500)
    body: str = Field(min_length=1, max_length=8000)


# ------------------------------------------------------------------ suppression (PL-06)
class SuppressionIn(BaseModel):
    email: str | None = Field(default=None, max_length=320)
    domain: str | None = Field(default=None, max_length=253)
    reason: Literal["manual", "do_not_contact", "complaint"] = "manual"
    note: str | None = Field(default=None, max_length=1000)


class SuppressionOut(BaseModel):
    id: uuid.UUID
    email: str | None
    domain: str | None
    reason: str
    note: str | None
    added_at: datetime

    model_config = {"from_attributes": True}


# ------------------------------------------------------------------ content (CS-01..CS-03)
class ContentCreate(BaseModel):
    type: ContentType
    source_type: ContentSource = "manual"
    source_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=300)
    brief: str | None = Field(default=None, max_length=4000)
    body: str | None = Field(default=None, max_length=20000)
    planned_for: date | None = None
    generate: bool = False


class ContentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    brief: str | None = Field(default=None, max_length=4000)
    body: str | None = Field(default=None, max_length=20000)
    planned_for: date | None = None


class PublishIn(BaseModel):
    url: str | None = Field(default=None, max_length=1000)
    published_on: date | None = None


class ContentOut(BaseModel):
    id: uuid.UUID
    type: str
    source_type: str
    source_id: uuid.UUID | None
    title: str
    brief: str | None
    body: str
    status: str
    planned_for: date | None
    published_at: datetime | None
    published_url: str | None
    owner_id: uuid.UUID | None
    owner_name: str | None
    approved_by_name: str | None
    approved_at: datetime | None
    ai_status: str
    ai_error: str | None
    created_at: datetime
    updated_at: datetime


class ContentSourceOption(BaseModel):
    id: uuid.UUID
    title: str
    kind: str
    detail: str | None = None
