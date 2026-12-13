"""Schemas for the tender AI quality report (Phase 1 acceptance: accuracy and alert latency)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class FieldAccuracy(BaseModel):
    field: str
    filled: int
    corrected: int
    accuracy: float | None
    filled_reviewed: int
    corrected_reviewed: int
    accuracy_reviewed: float | None


class OverallAccuracy(BaseModel):
    filled: int
    corrected: int
    accuracy: float | None
    filled_reviewed: int
    corrected_reviewed: int
    accuracy_reviewed: float | None


class Correction(BaseModel):
    tender_id: uuid.UUID
    title: str
    field: str
    ai_value: Any
    corrected_value: Any


class ExtractionReport(BaseModel):
    tenders: int
    reviewed: int
    target: float
    overall: OverallAccuracy
    fields: list[FieldAccuracy]
    recent_corrections: list[Correction]


class LatencyStats(BaseModel):
    median: float | None
    p90: float | None
    max: float | None


class AlertItem(BaseModel):
    tender_id: uuid.UUID
    title: str
    origin: str
    score: int | None
    published_at: datetime | None
    crawled_at: datetime
    alerted_at: datetime
    crawl_to_alert_seconds: int
    published_to_alert_seconds: int | None
    published_date_only: bool


class AlertReport(BaseModel):
    count: int
    target_seconds: int
    within_target: int
    crawl_to_alert: LatencyStats
    published_to_alert: LatencyStats
    items: list[AlertItem]


class TenderQualityReport(BaseModel):
    extraction: ExtractionReport
    alerts: AlertReport
