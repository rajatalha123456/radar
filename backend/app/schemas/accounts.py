"""Account Map API schemas (AM-01..AM-11)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel
from app.schemas.tenders import TenderListOut

BuyingRole = Literal["decision_maker", "influencer", "user", "gatekeeper"]
Consent = Literal["unknown", "business_contact", "opted_in", "opted_out"]
InteractionType = Literal["email", "call", "meeting", "event", "note"]
Stage = Literal["lead", "discovery_call", "nda_signed", "proposal", "negotiation", "won", "lost"]
OppSource = Literal["inbound", "tender", "regulatory", "referral", "outreach", "event"]
Priority = Literal["low", "normal", "high"]
TaskStatus = Literal["open", "done", "cancelled"]
Tier = Literal["A", "B", "C"]


class SignalOut(ORMModel):
    id: uuid.UUID
    account_id: uuid.UUID
    signal_type: str
    ref_type: str | None
    ref_id: uuid.UUID | None
    summary: str
    score: int | None
    created_at: datetime


class AccountOut(ORMModel):
    id: uuid.UUID
    name: str
    type: str = "other"
    type_name: str = "Other"
    account_type_id: uuid.UUID | None = None
    sectors: list[str] = []
    regulator: str | None
    city: str | None
    country: str
    website: str | None
    tier: str | None
    status: str
    owner_id: uuid.UUID | None
    warmth_score: int | None
    origin: str
    confidential: bool
    tags: list[str]
    open_opportunities: int = 0
    contact_count: int = 0
    created_at: datetime
    updated_at: datetime


class NextBestAction(BaseModel):
    action: str
    reason: str | None = None
    channel: str | None = None
    due_in_days: int | None = None
    confidence: float | None = None


class NextBestActionProblem(BaseModel):
    status: str
    error: str | None = None
    at: datetime


class AccountDetailOut(AccountOut):
    notes: str | None = None
    parent_account_id: uuid.UUID | None = None
    next_best_action: NextBestAction | None = None
    next_best_action_at: datetime | None = None
    # The latest failed or waiting suggestion run, newer than the stored suggestion (AM-08).
    next_best_action_problem: NextBestActionProblem | None = None
    signals: list[SignalOut] = []
    website_check: dict[str, Any] | None = None
    website_checked_at: datetime | None = None
    # Filled by the API: lists are kept short; the timeline has its own endpoint.
    tenders: list[TenderListOut] = []


class AccountCreate(BaseModel):
    name: str = Field(min_length=2, max_length=300)
    type: str | None = Field(default=None, max_length=80, description="Account type slug")
    sectors: list[str] = []
    regulator: str | None = Field(default=None, max_length=60)
    city: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=80)
    website: str | None = Field(default=None, max_length=300)
    tier: Tier | None = None
    status: str | None = None
    owner_id: uuid.UUID | None = None
    parent_account_id: uuid.UUID | None = None
    confidential: bool = False
    notes: str | None = None
    tags: list[str] = []


class AccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=300)
    type: str | None = Field(default=None, max_length=80)
    sectors: list[str] | None = None
    regulator: str | None = None
    city: str | None = None
    country: str | None = None
    website: str | None = None
    tier: Tier | None = None
    status: str | None = None
    owner_id: uuid.UUID | None = None
    parent_account_id: uuid.UUID | None = None
    confidential: bool | None = None
    notes: str | None = None
    tags: list[str] | None = None


class WarmthOut(BaseModel):
    score: int | None
    components: dict[str, int]


class TimelineItem(BaseModel):
    id: uuid.UUID
    kind: Literal["interaction", "signal"]
    type: str
    direction: str | None
    title: str
    body: str
    occurred_at: datetime
    contact_id: uuid.UUID | None
    contact_name: str | None
    score: int | None
    link: str | None


# ------------------------------------------------------------------ contacts
class ContactOut(ORMModel):
    id: uuid.UUID
    account_id: uuid.UUID | None
    account_name: str | None = None
    name: str
    designation: str | None
    buying_role: str | None
    email: str | None
    phone: str | None
    data_source: str
    consent_status: str
    do_not_contact: bool
    notes: str | None
    owner_id: uuid.UUID | None
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class ContactCreate(BaseModel):
    account_id: uuid.UUID | None = None
    name: str = Field(min_length=2, max_length=200)
    designation: str | None = Field(default=None, max_length=200)
    buying_role: BuyingRole | None = None
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=60)
    data_source: str = Field(min_length=2, max_length=200)
    consent_status: Consent = "unknown"
    do_not_contact: bool = False
    notes: str | None = None
    owner_id: uuid.UUID | None = None
    tags: list[str] = []


class ContactUpdate(BaseModel):
    account_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=200)
    designation: str | None = None
    buying_role: BuyingRole | None = None
    email: str | None = None
    phone: str | None = None
    data_source: str | None = Field(default=None, min_length=2, max_length=200)
    consent_status: Consent | None = None
    do_not_contact: bool | None = None
    notes: str | None = None
    owner_id: uuid.UUID | None = None
    tags: list[str] | None = None


class InteractionCreate(BaseModel):
    account_id: uuid.UUID
    contact_id: uuid.UUID | None = None
    type: InteractionType
    direction: Literal["in", "out"] | None = None
    subject: str | None = Field(default=None, max_length=500)
    body: str = Field(default="", max_length=20000)
    occurred_at: datetime | None = None


class InteractionOut(ORMModel):
    id: uuid.UUID
    account_id: uuid.UUID
    contact_id: uuid.UUID | None
    type: str
    direction: str | None
    subject: str | None
    body: str
    occurred_at: datetime
    mailbox_id: uuid.UUID | None


# ------------------------------------------------------------------ opportunities
class OpportunityOut(ORMModel):
    id: uuid.UUID
    account_id: uuid.UUID
    account_name: str | None = None
    primary_contact_id: uuid.UUID | None
    title: str
    stage: str
    value: Decimal | None
    currency: str
    probability: int | None
    expected_close: date | None
    source: str | None
    products: list[str]
    lost_reason: str | None
    closed_at: datetime | None
    position: int
    confidential: bool
    owner_id: uuid.UUID | None
    sectors: list[str] = []
    ref_type: str | None
    ref_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class OpportunityCreate(BaseModel):
    account_id: uuid.UUID
    title: str = Field(min_length=2, max_length=300)
    stage: Stage = "lead"
    primary_contact_id: uuid.UUID | None = None
    value: Decimal | None = Field(default=None, ge=0)
    currency: Literal["PKR", "USD"] = "PKR"
    probability: int | None = Field(default=None, ge=0, le=100)
    expected_close: date | None = None
    source: OppSource | None = None
    products: list[str] = []
    owner_id: uuid.UUID | None = None
    confidential: bool = False
    sectors: list[str] | None = None
    ref_type: str | None = None
    ref_id: uuid.UUID | None = None


class OpportunityUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    primary_contact_id: uuid.UUID | None = None
    value: Decimal | None = Field(default=None, ge=0)
    currency: Literal["PKR", "USD"] | None = None
    probability: int | None = Field(default=None, ge=0, le=100)
    expected_close: date | None = None
    source: OppSource | None = None
    products: list[str] | None = None
    lost_reason: str | None = None
    owner_id: uuid.UUID | None = None
    confidential: bool | None = None
    sectors: list[str] | None = None


class StageChange(BaseModel):
    stage: Stage
    position: int | None = None
    lost_reason: str | None = Field(default=None, max_length=2000)


class StageTotal(BaseModel):
    count: int
    PKR: Decimal
    USD: Decimal
    weighted_PKR: Decimal  # noqa: N815 - keys match the currency codes
    weighted_USD: Decimal  # noqa: N815


class PipelineOut(BaseModel):
    items: list[OpportunityOut]
    totals: dict[str, StageTotal]


# ------------------------------------------------------------------ tasks
class TaskOut(ORMModel):
    id: uuid.UUID
    title: str
    description: str | None
    due_at: datetime | None
    priority: str
    status: str
    assignee_id: uuid.UUID | None
    entity_type: str | None
    entity_id: uuid.UUID | None
    entity_label: str | None = None
    entity_link: str | None = None
    overdue: bool = False
    completed_at: datetime | None
    created_at: datetime


class TaskCreate(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    description: str | None = None
    due_at: datetime | None = None
    priority: Priority = "normal"
    assignee_id: uuid.UUID | None = None
    entity_type: (
        Literal["account", "contact", "opportunity", "tender", "regulatory_item"] | None
    ) = None
    entity_id: uuid.UUID | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    description: str | None = None
    due_at: datetime | None = None
    priority: Priority | None = None
    status: TaskStatus | None = None
    assignee_id: uuid.UUID | None = None


# ------------------------------------------------------------------ import and merge
class ImportReportOut(BaseModel):
    created: int
    updated: int
    skipped: int
    errors: list[dict[str, Any]]
    possible_duplicates: list[dict[str, Any]]


class MergeRequest(BaseModel):
    target_id: uuid.UUID
    source_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)


class DuplicatePair(BaseModel):
    a: dict[str, Any]
    b: dict[str, Any]
    reason: str
    score: float
