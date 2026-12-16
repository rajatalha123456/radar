"""Schemas for jobs, notifications, audit, AI usage."""

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, computed_field

from app.schemas.common import ORMModel


class JobRunOut(ORMModel):
    id: uuid.UUID
    job_name: str
    status: str
    trigger: str
    params: dict[str, Any]
    source_id: uuid.UUID | None = None
    retry_of_id: uuid.UUID | None
    started_at: datetime | None
    finished_at: datetime | None
    items_found: int
    items_new: int
    error: str | None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def duration_ms(self) -> int | None:
        if self.started_at and self.finished_at:
            return int((self.finished_at - self.started_at).total_seconds() * 1000)
        return None


class JobOut(BaseModel):
    name: str
    description: str
    schedule: str | None
    queue: str
    last_run: JobRunOut | None
    failed_runs: int


class RunJobIn(BaseModel):
    job_name: str


class NotificationOut(ORMModel):
    id: uuid.UUID
    type: str
    title: str
    body: str
    link: str | None
    channel: str
    status: str
    error: str | None
    sent_at: datetime | None
    read_at: datetime | None
    created_at: datetime


class TestNotificationIn(BaseModel):
    user_id: uuid.UUID
    channels: list[str] = Field(default_factory=lambda: ["in_app", "email", "telegram"])


class AuditOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    action: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    ip: str | None
    at: datetime


class AIUsageOut(ORMModel):
    provider: str
    model: str
    date: date
    requests: int
    input_tokens: int
    output_tokens: int
    errors_429: int
    failures: int


class AIRunIn(BaseModel):
    task_id: str = "tender_filter"
    inputs: dict[str, Any]
    data_level: str = Field(default="public", pattern="^(public|internal)$")


class AIRunOut(BaseModel):
    status: str
    output: dict[str, Any] | None
    result_id: uuid.UUID
    provider: str | None
    model: str | None
    cached: bool
    retry_at: datetime | None
    errors: list[str]


# ------------------------------------------------------------------ mail checks (ENG-02)
class MailTestOut(BaseModel):
    ok: bool
    message: str


class MailFailureOut(BaseModel):
    at: datetime
    error: str


class SmtpStatusOut(BaseModel):
    configured: bool
    host: str | None
    port: int
    security: str  # ssl | starttls | none
    sender: str
    username_set: bool
    password_set: bool
    alerts_per_hour: int
    sent_last_hour: int
    waiting: int
    last_failure: MailFailureOut | None


class TestAlertResult(BaseModel):
    __test__ = False  # not a pytest class

    channel: str
    ok: bool
    message: str
