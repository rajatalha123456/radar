"""Celery tasks. Business logic lives in services; tasks only open sessions and handle retries.

NFR-07: jobs retry 3 times with exponential backoff; the final failure alerts the Admin.
AI tasks run on the `ai` queue and re-queue themselves when the AI quota is used up.
"""

import uuid
from datetime import UTC, datetime

from celery import Task

from app.ai.llm_service import QuotaExhausted, QuotaWait
from app.core.db import get_sessionmaker
from app.services import (
    account_ai,
    brief_service,
    content_service,
    job_service,
    kb_service,
    meeting_service,
    notification_service,
    outreach_replies,
    proposal_service,
    regulatory_ai,
    signal_ai,
    tender_ai,
)
from app.workers.celery_app import celery_app

MAX_RETRIES = 3


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="app.workers.tasks.run_job")
def run_job(
    self: Task, job_name: str, run_id: str | None, params: dict[str, str] | None = None
) -> str:
    final = self.request.retries >= MAX_RETRIES
    with get_sessionmaker()() as db:
        if run_id is None:  # scheduled by beat: create the run row first
            run_id = str(job_service.new_scheduled_run(db, job_name, params).id)
        try:
            run = job_service.execute(db, job_name, uuid.UUID(run_id), final_attempt=final)
        except Exception as exc:
            if final:
                raise
            # Keep the same run row across retries so the monitor shows one run.
            raise self.retry(
                exc=exc, countdown=30 * 2**self.request.retries, args=[job_name, run_id, params]
            ) from exc
        return str(run.id)


DEFER_SECONDS = 600


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="app.workers.tasks.deliver_notification")
def deliver_notification(self: Task, notification_id: str) -> str:
    with get_sessionmaker()() as db:
        n = notification_service.deliver(db, uuid.UUID(notification_id))
        if n.status == "deferred":
            # Hourly e-mail limit (ENG-02): try again later; this is not a failure.
            deliver_notification.apply_async(args=[notification_id], countdown=DEFER_SECONDS)
            return n.status
        if n.status == "failed" and self.request.retries < MAX_RETRIES:
            n.status = "pending"
            db.commit()
            raise self.retry(countdown=30 * 2**self.request.retries)
        return n.status


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.embed_kb_item")
def embed_kb_item(self: Task, item_id: str) -> str:
    with get_sessionmaker()() as db:
        try:
            return kb_service.embed_item(db, uuid.UUID(item_id))
        except QuotaWait as exc:
            raise self.retry(countdown=max(10, int(exc.seconds))) from exc
        except QuotaExhausted as exc:
            # Re-queue for after the daily reset ("waiting_quota", Section 7 rule 3).
            raise self.retry(eta=exc.retry_at.astimezone(UTC)) from exc


def _requeue_on_quota(task: Task, exc: Exception) -> None:
    if isinstance(exc, QuotaWait):
        raise task.retry(countdown=max(10, int(exc.seconds))) from exc
    if isinstance(exc, QuotaExhausted):
        raise task.retry(eta=exc.retry_at.astimezone(UTC)) from exc
    raise exc


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.process_tender")
def process_tender(self: Task, tender_id: str) -> str:
    """TR-04/05: filter, extract and score one tender on the `ai` queue."""
    with get_sessionmaker()() as db:
        try:
            return tender_ai.process_tender(db, uuid.UUID(tender_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.assess_go_no_go")
def assess_go_no_go(self: Task, tender_id: str) -> str:
    """TR-08: Go/No-Go assistant on the `ai` queue."""
    with get_sessionmaker()() as db:
        try:
            return tender_ai.assess_go_no_go(db, uuid.UUID(tender_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.process_regulatory_item")
def process_regulatory_item(self: Task, item_id: str) -> str:
    """RW-03..05: summarise one regulatory item, link accounts, create tasks (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return regulatory_ai.process_item(db, uuid.UUID(item_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.process_signal")
def process_signal(self: Task, signal_id: str) -> str:
    """SG-04/05: score one private-sector signal (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return signal_ai.process_signal(db, uuid.UUID(signal_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.process_inquiry_brief")
def process_inquiry_brief(self: Task, inquiry_id: str) -> str:
    """AA-02: research brief for a new inquiry (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return brief_service.process_brief(db, uuid.UUID(inquiry_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.transcribe_meeting")
def transcribe_meeting(self: Task, meeting_id: str) -> str:
    """AA-05: Whisper transcription of a call recording (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return meeting_service.transcribe(db, uuid.UUID(meeting_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.meeting_notes")
def meeting_notes(self: Task, meeting_id: str) -> str:
    """AA-05: structured call notes from a transcript or pasted notes (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return meeting_service.make_notes(db, uuid.UUID(meeting_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.proposal_draft")
def proposal_draft(self: Task, version_id: str) -> str:
    """AA-06: AI proposal draft for one version (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return proposal_service.generate(db, uuid.UUID(version_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.classify_reply")
def classify_reply(self: Task, message_id: str) -> str:
    """PL-05: classify one outreach reply (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return outreach_replies.classify(db, uuid.UUID(message_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.content_draft")
def content_draft(self: Task, item_id: str) -> str:
    """CS-01: AI draft for one content item (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return content_service.generate(db, uuid.UUID(item_id))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(bind=True, max_retries=2, name="app.workers.tasks.suggest_next_action")
def suggest_next_action(self: Task, account_id: str) -> str:
    """AM-08: next best action for one account (`ai` queue)."""
    with get_sessionmaker()() as db:
        try:
            return str(account_ai.suggest(db, uuid.UUID(account_id)).get("action"))
        except (QuotaWait, QuotaExhausted) as exc:
            _requeue_on_quota(self, exc)
            raise


@celery_app.task(name="app.workers.tasks.ping")
def ping() -> str:
    return datetime.now(UTC).isoformat()
