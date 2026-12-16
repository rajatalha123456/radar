"""Architect Assist API schemas (AA-01..AA-08)."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.common import ORMModel


# ------------------------------------------------------------------ inquiries
class InquiryCreate(BaseModel):
    """Manual entry (WhatsApp or phone) by a logged-in user."""

    channel: Literal["whatsapp_manual", "phone", "email", "web_form"] = "phone"
    name: str | None = Field(default=None, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=60)
    company: str | None = Field(default=None, max_length=300)
    website: str | None = Field(default=None, max_length=300)
    message: str = Field(default="", max_length=10_000)
    account_id: uuid.UUID | None = None
    received_at: datetime | None = None


class WebInquiry(BaseModel):
    """The novulabs.net Quick Inquiry form. Extra fields are kept in raw_payload only."""

    model_config = ConfigDict(extra="allow")

    name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=60)
    company: str | None = Field(default=None, max_length=300)
    website: str | None = Field(default=None, max_length=300)
    message: str = Field(default="", max_length=10_000)


class InquiryUpdate(BaseModel):
    assigned_architect_id: uuid.UUID | None = None
    status: Literal["new", "assigned", "contacted", "closed"] | None = None


class InquiryOut(ORMModel):
    id: uuid.UUID
    channel: str
    name: str | None
    email: str | None
    phone: str | None
    company: str | None
    website: str | None
    message: str
    account_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    opportunity_id: uuid.UUID | None
    assigned_architect_id: uuid.UUID | None
    architect_name: str | None = None
    account_name: str | None = None
    routing_reason: str | None
    brief: dict[str, Any] | None
    brief_status: str
    brief_error: str | None
    brief_at: datetime | None
    status: str
    received_at: datetime
    # Speed to lead (ENG-05): set by "First contact made".
    first_contact_at: datetime | None = None
    first_contact_by_name: str | None = None
    created_at: datetime


class FirstContactIn(BaseModel):
    # Default: now. Give the real time when the contact was made earlier (for example a call
    # made before the inquiry was entered). Never before the inquiry was received.
    at: datetime | None = None


class WebhookAck(BaseModel):
    ok: bool = True
    id: uuid.UUID
    created: bool


class ReplyDraft(BaseModel):
    text: str


# ------------------------------------------------------------------ meetings
class Attendee(BaseModel):
    name: str = Field(max_length=200)
    role: str | None = Field(default=None, max_length=200)
    side: Literal["client", "novulabs"] = "client"


class MeetingCreate(BaseModel):
    type: Literal["discovery", "follow_up"] = "discovery"
    scheduled_at: datetime | None = None
    held_at: datetime | None = None
    attendees: list[Attendee] = Field(default_factory=list, max_length=30)
    pasted_notes: str | None = Field(default=None, max_length=60_000)


class MeetingUpdate(BaseModel):
    type: Literal["discovery", "follow_up"] | None = None
    scheduled_at: datetime | None = None
    held_at: datetime | None = None
    attendees: list[Attendee] | None = Field(default=None, max_length=30)
    pasted_notes: str | None = Field(default=None, max_length=60_000)


class NotesRequest(BaseModel):
    pasted_notes: str | None = Field(default=None, max_length=60_000)


class NotesEdit(BaseModel):
    notes: dict[str, Any]


class MeetingOut(ORMModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    type: str
    scheduled_at: datetime | None
    held_at: datetime | None
    attendees: list[dict[str, Any]]
    recording_file_id: uuid.UUID | None
    transcript: str | None
    transcript_status: str
    pasted_notes: str | None
    notes: dict[str, Any] | None
    notes_status: str
    ai_error: str | None
    created_at: datetime


# ------------------------------------------------------------------ NDA
class NdaCreate(BaseModel):
    """Optional overrides of the fields filled from the account and contact."""

    fields: dict[str, Any] = Field(default_factory=dict)


class NdaStatus(BaseModel):
    status: Literal["draft", "sent", "signed"]


class NdaOut(ORMModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    file_id: uuid.UUID | None
    signed_file_id: uuid.UUID | None
    status: str
    fields: dict[str, Any]
    sent_at: datetime | None
    signed_at: datetime | None
    created_at: datetime


# ------------------------------------------------------------------ proposals
class ProposalCreate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    generate: bool = True


class VersionCreate(BaseModel):
    """generate = AI draft from the notes; otherwise copy the current version (+ content)."""

    generate: bool = False
    content: dict[str, Any] | None = None


class VersionUpdate(BaseModel):
    content: dict[str, Any]


class Decision(BaseModel):
    comments: str | None = Field(default=None, max_length=5000)


class Outcome(BaseModel):
    outcome: Literal["accepted", "rejected"]


class VersionOut(ORMModel):
    id: uuid.UUID
    proposal_id: uuid.UUID
    version: int
    status: str
    content: dict[str, Any]
    estimate: dict[str, Any]
    ai_status: str
    ai_error: str | None
    docx_file_id: uuid.UUID | None
    pdf_file_id: uuid.UUID | None
    submitted_by: uuid.UUID | None
    submitted_at: datetime | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    review_comments: str | None
    created_at: datetime


class ProposalOut(ORMModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    title: str
    current_version: int
    status: str
    sla_start_at: datetime | None
    sla_due_at: datetime | None
    sla_alerts: list[int]
    sla_breached: bool
    sent_at: datetime | None
    decided_at: datetime | None
    sla: dict[str, Any] = Field(default_factory=dict)
    versions: list[VersionOut] = Field(default_factory=list)


class ExportOut(BaseModel):
    file_id: uuid.UUID
    filename: str
    format: str


# ------------------------------------------------------------------ workspace
class WorkspaceOut(BaseModel):
    opportunity: dict[str, Any]
    account: dict[str, Any] | None
    contact: dict[str, Any] | None
    inquiries: list[InquiryOut]
    meetings: list[MeetingOut]
    ndas: list[NdaOut]
    proposal: ProposalOut | None
    can_write: bool
    can_approve: bool


# ------------------------------------------------------------------ admin
class HolidayIn(BaseModel):
    date: date
    name: str = Field(min_length=2, max_length=200)


class HolidayOut(ORMModel):
    id: uuid.UUID
    date: date
    name: str


class TemplateInfo(BaseModel):
    kind: str
    custom: bool
    file_id: uuid.UUID | None = None
    filename: str | None = None
