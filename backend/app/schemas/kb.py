import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import ORMModel

KBType = Literal["capability", "product", "case_study", "company_doc", "text_block", "cv"]


class KBItemBase(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(default="", max_length=500_000)
    sectors: list[str] = Field(default_factory=list, description="Sector slugs (SEC-04)")
    technologies: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    is_nda: bool = False
    issue_date: date | None = None
    expiry_date: date | None = None
    tags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _dates(self) -> "KBItemBase":
        if self.issue_date and self.expiry_date and self.expiry_date < self.issue_date:
            raise ValueError("expiry_date is before issue_date")
        return self


class KBItemCreate(KBItemBase):
    type: KBType


class KBItemUpdate(BaseModel):
    type: KBType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    body: str | None = Field(default=None, max_length=500_000)
    sectors: list[str] | None = None
    technologies: list[str] | None = None
    keywords: list[str] | None = None
    attributes: dict[str, Any] | None = None
    is_nda: bool | None = None
    issue_date: date | None = None
    expiry_date: date | None = None
    tags: list[str] | None = None


class KBItemOut(ORMModel):
    id: uuid.UUID
    type: str
    title: str
    body: str
    sectors: list[str] = Field(default_factory=list)
    technologies: list[str]
    keywords: list[str]
    attributes: dict[str, Any]
    is_nda: bool
    file_id: uuid.UUID | None
    issue_date: date | None
    expiry_date: date | None
    embedding_status: str
    tags: list[str]
    owner_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class SearchHitOut(BaseModel):
    chunk_id: str
    item_id: uuid.UUID
    title: str
    type: str
    sectors: list[str]
    text: str
    score: float


class SearchOut(BaseModel):
    mode: str
    note: str | None
    hits: list[SearchHitOut]


class RateCardIn(BaseModel):
    role: str = Field(min_length=1, max_length=120)
    rate_pkr: Decimal = Field(ge=0)
    rate_usd: Decimal = Field(ge=0)
    notes: str | None = None


class RateCardOut(ORMModel):
    id: uuid.UUID
    role: str
    rate_pkr: Decimal
    rate_usd: Decimal
    notes: str | None
