"""Schemas for sources and tenders (TR-01..TR-14). Sectors are slugs from the database
(SEC-04)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, computed_field

from app.schemas.common import ORMModel

Stage = Literal[
    "new",
    "reviewing",
    "go_no_go",
    "preparing",
    "submitted",
    "won",
    "lost",
    "cancelled",
    "not_pursued",
]


# ------------------------------------------------------------------ sources
class AdapterOut(BaseModel):
    key: str
    module: str
    name: str
    config_help: dict[str, str]


class SourceOut(ORMModel):
    id: uuid.UUID
    module: str
    name: str
    adapter_key: str
    base_url: str
    config: dict[str, Any]
    schedule_cron: str
    rate_limit_seconds: int
    enabled: bool
    last_success_at: datetime | None
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    consecutive_empty_runs: int
    notes: str | None
    account_type_slugs: list[str] = Field(default_factory=list)
    sectors: list[str] = Field(default_factory=list)
    health: str = "never"


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=200)
    adapter_key: str = Field(min_length=2, max_length=100)
    base_url: HttpUrl
    config: dict[str, Any] = Field(default_factory=dict)
    # D-78: hourly Mon-Sat 09:00-18:00 PKT, twice a day on Sundays; several crons split by ";".
    schedule_cron: str | None = None
    rate_limit_seconds: int = Field(default=3, ge=3, le=3600)
    enabled: bool = True
    notes: str | None = None
    # RW-07: the sectors and account types a (regulatory) source covers.
    sectors: list[str] = Field(default_factory=list)
    account_type_slugs: list[str] = Field(default_factory=list)


class SourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=200)
    base_url: HttpUrl | None = None
    config: dict[str, Any] | None = None
    schedule_cron: str | None = None
    rate_limit_seconds: int | None = Field(default=None, ge=3, le=3600)
    enabled: bool | None = None
    notes: str | None = None
    sectors: list[str] | None = None
    account_type_slugs: list[str] | None = None


# ------------------------------------------------------------------ tenders
class TenderListOut(ORMModel):
    id: uuid.UUID
    title: str
    agency_name: str | None
    account_id: uuid.UUID | None
    external_ref: str | None
    origin: str
    sectors: list[str] = Field(default_factory=list)
    category: str | None
    published_at: datetime | None
    closing_at: datetime | None
    score: int | None
    is_it_related: bool | None
    ai_status: str
    stage: str
    owner_id: uuid.UUID | None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def days_left(self) -> int | None:
        if self.closing_at is None:
            return None
        from app.services.tender_service import PKT, today_pkt

        return (self.closing_at.astimezone(PKT).date() - today_pkt()).days


class TenderFileOut(BaseModel):
    id: uuid.UUID
    file_id: uuid.UUID
    kind: str
    source_url: str | None
    name: str
    mime_type: str
    size: int
    ocr_used: bool
    created_at: datetime


class TenderOut(TenderListOut):
    url: str | None
    source_id: uuid.UUID | None
    reference_no: str | None
    opening_at: datetime | None
    tender_fee: Decimal | None
    bid_security: Decimal | None
    bid_security_note: str | None
    currency: str
    method: str | None
    location: str | None
    contact: dict[str, Any]
    eligibility: list[str]
    required_docs: list[str]
    description: str | None
    ai_error: str | None
    ai_fields: list[str]
    corrected_fields: list[str]
    filter_reason: str | None
    score_reason: str | None
    score_details: dict[str, Any]
    alerted_at: datetime | None
    go_no_go: dict[str, Any]
    go_no_go_status: str
    decision: str | None
    decision_reason: str | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    raw_text: str
    files: list[TenderFileOut] = Field(default_factory=list)
    account_name: str | None = None
    source_name: str | None = None
    owner_name: str | None = None
    # How each sector tag was made: ai / keyword / user (SEC-04).
    sector_tags: list[dict[str, str]] = Field(default_factory=list)
    # Titles of the knowledge-base items cited in score_details, by item id.
    kb_titles: dict[str, str] = Field(default_factory=dict)
    award: "AwardOut | None" = None


class TenderCreate(BaseModel):
    """Add a tender by hand (risk mitigation when a source breaks)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=1000)
    agency_name: str | None = Field(default=None, max_length=500)
    url: HttpUrl | None = None
    external_ref: str | None = Field(default=None, max_length=120)
    reference_no: str | None = Field(default=None, max_length=200)
    sectors: list[str] | None = None
    category: str | None = Field(default=None, max_length=200)
    published_at: datetime | None = None
    closing_at: datetime | None = None
    description: str | None = None


class TenderUpdate(BaseModel):
    """Manual corrections. Changing an AI-filled field removes its AI badge."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=1000)
    agency_name: str | None = Field(default=None, max_length=500)
    url: str | None = Field(default=None, max_length=1000)
    reference_no: str | None = Field(default=None, max_length=200)
    sectors: list[str] | None = None
    category: str | None = Field(default=None, max_length=200)
    published_at: datetime | None = None
    closing_at: datetime | None = None
    opening_at: datetime | None = None
    tender_fee: Decimal | None = Field(default=None, ge=0)
    bid_security: Decimal | None = Field(default=None, ge=0)
    bid_security_note: str | None = Field(default=None, max_length=300)
    currency: Literal["PKR", "USD"] | None = None
    method: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=300)
    contact: dict[str, str] | None = None
    eligibility: list[str] | None = None
    required_docs: list[str] | None = None
    description: str | None = None
    owner_id: uuid.UUID | None = None


class ScoreCorrection(BaseModel):
    score: int = Field(ge=0, le=100)
    reason: str | None = Field(default=None, max_length=1000)


class StageChange(BaseModel):
    stage: Stage
    reason: str = Field(min_length=3, max_length=1000)


class Decision(BaseModel):
    decision: Literal["go", "no_go"]
    reason: str = Field(min_length=3, max_length=2000)


class EventOut(ORMModel):
    id: uuid.UUID
    type: str
    data: dict[str, Any]
    created_by: uuid.UUID | None
    created_at: datetime


class ChecklistItemOut(ORMModel):
    id: uuid.UUID
    position: int
    item: str
    required: bool
    kb_item_id: uuid.UUID | None
    status: str
    notes: str | None


class ChecklistItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: str = Field(min_length=2, max_length=500)
    required: bool = True
    kb_item_id: uuid.UUID | None = None
    status: Literal["missing", "ready", "not_applicable"] = "missing"
    notes: str | None = Field(default=None, max_length=2000)


class ChecklistItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    item: str | None = Field(default=None, min_length=2, max_length=500)
    required: bool | None = None
    kb_item_id: uuid.UUID | None = None
    status: Literal["missing", "ready", "not_applicable"] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class ChecklistPatch(BaseModel):
    """PATCH /tenders/{id}/checklist: update, add and delete items in one call."""

    model_config = ConfigDict(extra="forbid")

    update: list[ChecklistItemUpdate] = Field(default_factory=list)
    add: list[ChecklistItemIn] = Field(default_factory=list)
    delete: list[uuid.UUID] = Field(default_factory=list)


class AwardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    winner_name: str = Field(min_length=2, max_length=300)
    amount: Decimal | None = Field(default=None, ge=0)
    currency: Literal["PKR", "USD"] = "PKR"
    awarded_at: date | None = None
    notes: str | None = Field(default=None, max_length=2000)


class AwardOut(ORMModel):
    winner_name: str
    amount: Decimal | None
    currency: str
    awarded_at: date | None
    notes: str | None


class BidPackOut(BaseModel):
    docx_file_id: uuid.UUID
    zip_file_id: uuid.UUID


class TodayOut(BaseModel):
    high_score: list[TenderListOut]
    deadlines_this_week: list[TenderListOut]
    my_open_tenders: int


class BoardColumn(BaseModel):
    stage: str
    total: int
    items: list[TenderListOut]


TenderOut.model_rebuild()
