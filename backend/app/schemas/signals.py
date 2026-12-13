"""Private-sector signals and KB coverage API schemas (M9, SEC-05)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

SignalType = Literal["hiring", "website", "growth", "directory", "news", "manual"]


class SignalListOut(ORMModel):
    id: uuid.UUID
    signal_type: str
    title: str | None
    url: str | None
    company_name: str | None
    account_id: uuid.UUID | None
    account_name: str | None = None
    city: str | None
    published_at: datetime | None
    created_at: datetime
    likely_need: str | None
    opportunity_score: int | None
    reason: str | None
    opening_line: str | None
    status: str
    ai_status: str
    source_name: str | None = None
    sectors: list[str] = []


class SignalDetailOut(SignalListOut):
    raw_text: str
    origin: str
    ai_error: str | None
    ai_details: dict[str, Any]
    dismiss_reason: str | None
    actioned_at: datetime | None
    opportunity_id: uuid.UUID | None
    alerted_at: datetime | None


class SignalCreate(BaseModel):
    """SG-07: something a team member heard or saw."""

    title: str = Field(min_length=3, max_length=500)
    details: str = Field(default="", max_length=8000)
    signal_type: SignalType = "manual"
    account_id: uuid.UUID | None = None
    company_name: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=1000)
    sectors: list[str] = []


class SignalLink(BaseModel):
    account_id: uuid.UUID | None = None
    company_name: str | None = Field(default=None, max_length=300)


class SignalToOpportunity(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    value: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="PKR", min_length=3, max_length=3)


class SignalToProductLane(BaseModel):
    product_kb_id: uuid.UUID


class SignalDismiss(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ProductOption(ORMModel):
    id: uuid.UUID
    title: str


class CoverageRow(BaseModel):
    slug: str
    name: str
    capabilities: int
    case_studies: int
    products: int
    warnings: list[str]


class CoverageReport(BaseModel):
    sectors: list[CoverageRow]
    with_warnings: int
