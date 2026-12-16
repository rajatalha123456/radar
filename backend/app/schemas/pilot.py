"""Schemas for pilot support: feedback (ENG-03) and the usage report (ENG-04)."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

FeedbackStatus = Literal["new", "triaged", "fixed", "wont_fix"]


class FeedbackOut(BaseModel):
    id: uuid.UUID
    kind: str
    page_url: str
    text: str
    screenshot_file_id: uuid.UUID | None
    user_agent: str | None
    status: str
    admin_note: str | None
    user_name: str | None
    user_email: str | None
    created_at: datetime
    updated_at: datetime


class FeedbackPage(BaseModel):
    items: list[FeedbackOut]
    total: int
    page: int
    page_size: int
    counts: dict[str, int]


class FeedbackUpdate(BaseModel):
    status: FeedbackStatus | None = None
    admin_note: str | None = Field(default=None, max_length=5000)


class PageViewIn(BaseModel):
    path: str = Field(max_length=500)


class UsageWeek(BaseModel):
    week: date
    logins: int
    active_days: int
    screens: int
    tenders_reviewed: int
    decisions: int
    inquiries_handled: int
    ai_corrections: int


class UsageTotals(BaseModel):
    logins: int
    active_days: int
    screens: int
    tenders_reviewed: int
    decisions: int
    inquiries_handled: int
    ai_corrections: int


class UsageUser(BaseModel):
    user_id: uuid.UUID
    name: str
    email: str
    roles: list[str]
    is_active: bool
    weeks: list[UsageWeek]
    totals: UsageTotals


class UsageScreen(BaseModel):
    path: str
    views: int
    users: int


class SpeedToLead(BaseModel):
    inquiries: int
    contacted: int
    median_minutes: float | None
    within_hour: int


class UsageReport(BaseModel):
    weeks: list[date]
    speed_to_lead: SpeedToLead
    users: list[UsageUser]
    screens: list[UsageScreen]
