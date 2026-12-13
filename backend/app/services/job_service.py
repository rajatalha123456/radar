"""Job registry and run tracking for the job monitor (CORE-06, NFR-07)."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, NotFound
from app.models.core import JobRun, Source, User
from app.services import kb_service, notification_service, settings_service

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobDef:
    name: str
    description: str
    schedule_key: str | None  # key in settings["schedules"]; None = manual / event only
    queue: str = "default"
    # Runs once per source; scheduled from each source's own schedule_cron (TR-02).
    per_source: bool = False


JOBS: dict[str, JobDef] = {
    "kb_doc_expiry_check": JobDef(
        "kb_doc_expiry_check",
        "KB-04: alert owners and Bid Coordinators about company documents that expire soon",
        "kb_doc_expiry_check",
    ),
    "kb_reembed_pending": JobDef(
        "kb_reembed_pending",
        "KB-07: re-queue knowledge-base items whose embeddings are pending or waited for quota",
        "kb_reembed_pending",
    ),
    "tender_crawl": JobDef(
        "tender_crawl",
        "TR-01..03: crawl one tender source, store new tenders and their documents",
        None,
        per_source=True,
    ),
    "tender_ai_pending": JobDef(
        "tender_ai_pending",
        "TR-04/05: re-queue tenders still waiting for AI (no key, quota or pending)",
        "tender_ai_pending",
    ),
    "tender_digest": JobDef(
        "tender_digest",
        "TR-06: daily digest of new tenders scored above the digest threshold",
        "tender_digest",
    ),
    "tender_deadline_reminders": JobDef(
        "tender_deadline_reminders",
        "TR-10: reminders 7, 3 and 1 day before closing and on the closing day",
        "tender_deadline_reminders",
    ),
    "regulatory_crawl": JobDef(
        "regulatory_crawl",
        "RW-01/02/07: crawl one regulatory source, store new notices and their documents",
        None,
        per_source=True,
    ),
    "account_list_import": JobDef(
        "account_list_import",
        "AM-02: import accounts from a public list of licensed institutions",
        None,
        per_source=True,
    ),
    "regulatory_ai_pending": JobDef(
        "regulatory_ai_pending",
        "RW-03: re-queue regulatory items still waiting for AI (no key, quota or pending)",
        "regulatory_ai_pending",
    ),
    "signal_crawl": JobDef(
        "signal_crawl",
        "SG-01/02: crawl one private-sector signal source and store new items",
        None,
        per_source=True,
    ),
    "signal_ai_pending": JobDef(
        "signal_ai_pending",
        "SG-04: re-queue signals still waiting for AI (no key, quota or pending)",
        "signal_ai_pending",
    ),
    "website_check": JobDef(
        "website_check",
        "SG-03: monthly check of account websites (HTTPS, speed, mobile, age, technology)",
        "website_check",
    ),
    "warmth_recalc": JobDef(
        "warmth_recalc",
        "AM-07: recalculate every account's warmth score (nightly)",
        "warmth_recalc",
    ),
    "task_overdue": JobDef(
        "task_overdue",
        "AM-06: notify assignees of overdue tasks",
        "task_overdue",
    ),
    "mailbox_poll": JobDef(
        "mailbox_poll",
        "AM-09: read connected mailboxes and log e-mails with known contacts",
        "mailbox_poll",
    ),
    "proposal_sla_check": JobDef(
        "proposal_sla_check",
        "AA-08: proposal SLA alerts on business day 3 and 4, and the breach flag",
        "proposal_sla_check",
    ),
    "inquiry_brief_pending": JobDef(
        "inquiry_brief_pending",
        "AA-02: re-queue research briefs still waiting for AI (no key, quota or pending)",
        "inquiry_brief_pending",
    ),
    "outreach_send": JobDef(
        "outreach_send",
        "PL-04: send due sequence steps (approved sequences, window, limits, suppression)",
        "outreach_send",
    ),
    "outreach_ai_pending": JobDef(
        "outreach_ai_pending",
        "PL-05, CS-01: re-queue reply classification and content drafts waiting for AI",
        "outreach_ai_pending",
    ),
    "weekly_digest": JobDef(
        "weekly_digest",
        "AN-02: Monday 09:00 digest to Directors: last week's numbers, top new opportunities, "
        "upcoming deadlines",
        "weekly_digest",
    ),
}


def get_job(name: str) -> JobDef:
    if name not in JOBS:
        raise NotFound(f"Unknown job '{name}'")
    return JOBS[name]


def _enqueue_default(job_name: str, run_id: uuid.UUID) -> str | None:
    from app.workers.tasks import run_job

    result = run_job.apply_async(args=[job_name, str(run_id)], queue=JOBS[job_name].queue)
    return str(result.id)


# Replaced in tests so jobs run inline.
enqueue: Callable[[str, uuid.UUID], str | None] = _enqueue_default


def start_run(
    db: Session,
    job_name: str,
    *,
    trigger: str,
    params: dict[str, Any] | None = None,
    retry_of: uuid.UUID | None = None,
    source: Source | None = None,
) -> JobRun:
    """Queue a job run (manual 'run now' or 'retry')."""
    job = get_job(job_name)
    params = dict(params or {})
    if job.per_source and source is None:
        source = (
            db.get(Source, uuid.UUID(str(params.get("source_id"))))
            if params.get("source_id")
            else None
        )
        if source is None:
            raise AppError(f"Job '{job_name}' needs a source", code="source_required")
    if source is not None:
        params["source_id"] = str(source.id)
    run = JobRun(
        job_name=job_name,
        status="queued",
        trigger=trigger,
        params=params,
        retry_of_id=retry_of,
        source_id=source.id if source else None,
    )
    db.add(run)
    db.commit()
    run.celery_task_id = enqueue(job_name, run.id)
    db.commit()
    return run


def new_scheduled_run(db: Session, job_name: str, params: dict[str, Any] | None = None) -> JobRun:
    get_job(job_name)
    params = params or {}
    source_id = uuid.UUID(params["source_id"]) if params.get("source_id") else None
    run = JobRun(
        job_name=job_name,
        status="queued",
        trigger="schedule",
        params=params,
        source_id=source_id,
    )
    db.add(run)
    db.commit()
    return run


def retry_run(db: Session, run_id: uuid.UUID) -> JobRun:
    old = db.get(JobRun, run_id)
    if old is None:
        raise NotFound("Job run not found")
    if old.status in ("queued", "running"):
        raise AppError("Job run is still in progress", code="job_in_progress", status_code=409)
    return start_run(db, old.job_name, trigger="retry", params=old.params, retry_of=old.id)


# --------------------------------------------------------------------- job bodies
def check_document_expiry(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    """KB-04: alert N days before a company document expires. Idempotent per document/expiry."""
    days = int(settings_service.get(db, "thresholds")["kb_doc_expiry_alert_days"])
    docs = kb_service.expiring_documents(db, days)
    coordinators = list(
        db.scalars(
            select(User).where(User.roles.contains(["bid_coordinator"]), User.is_active.is_(True))
        )
    )
    sent = 0
    for doc in docs:
        recipients = {u.id: u for u in coordinators}
        if doc.owner_id and (owner := db.get(User, doc.owner_id)) and owner.is_active:
            recipients[owner.id] = owner
        if not recipients:
            recipients = {
                u.id: u for u in db.scalars(select(User).where(User.roles.contains(["admin"])))
            }
        for user in recipients.values():
            created = notification_service.notify(
                db,
                user,
                event_type="kb_doc_expiry",
                title=f"Company document expires on {doc.expiry_date}: {doc.title}",
                body="Renew it before it is needed for a tender.",
                link=f"/kb/{doc.id}",
                dedupe_key=f"kb_expiry:{doc.id}:{doc.expiry_date}",
            )
            sent += len(created)
    return len(docs), sent


def reembed_pending(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.models.kb import KBItem

    ids = list(
        db.scalars(
            select(KBItem.id).where(
                KBItem.deleted_at.is_(None),
                KBItem.embedding_status.in_(("pending", "waiting_quota", "failed")),
            )
        )
    )
    for item_id in ids:
        kb_service.enqueue_embedding(item_id)
    return len(ids), len(ids)


def crawl_tender_source(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import crawl_service

    source_id = (run.params or {}).get("source_id") if run else None
    source = db.get(Source, uuid.UUID(str(source_id))) if source_id else None
    if source is None:
        raise NotFound("Source for this crawl run not found")
    if not source.enabled:
        return 0, 0
    return crawl_service.crawl_source(db, source, run)


def requeue_tender_ai(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from datetime import timedelta

    from app.models.tenders import Tender
    from app.services import tender_service

    ids = list(
        db.scalars(
            select(Tender.id)
            .where(
                Tender.deleted_at.is_(None),
                Tender.ai_status.in_(("pending", "waiting_quota", "ai_unavailable")),
                Tender.created_at >= utcnow() - timedelta(days=14),
            )
            .order_by(Tender.created_at.desc())
            .limit(200)
        )
    )
    for tender_id in ids:
        tender_service.enqueue_ai(tender_id)
    return len(ids), len(ids)


def tender_digest(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import tender_service

    return tender_service.send_daily_digest(db)


def tender_reminders(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import tender_service

    return tender_service.send_deadline_reminders(db)


def _source_for(db: Session, run: JobRun | None) -> Source | None:
    source_id = (run.params or {}).get("source_id") if run else None
    source = db.get(Source, uuid.UUID(str(source_id))) if source_id else None
    if source is None:
        raise NotFound("Source for this run not found")
    return source if source.enabled else None


def crawl_regulatory_source(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import reg_crawl_service

    source = _source_for(db, run)
    return reg_crawl_service.crawl_regulatory_source(db, source, run) if source else (0, 0)


def import_account_list(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import reg_crawl_service

    source = _source_for(db, run)
    return reg_crawl_service.import_account_list(db, source, run) if source else (0, 0)


def requeue_regulatory_ai(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from datetime import timedelta

    from app.models.regulatory import RegulatoryItem
    from app.services import regulatory_service

    ids = list(
        db.scalars(
            select(RegulatoryItem.id)
            .where(
                RegulatoryItem.deleted_at.is_(None),
                RegulatoryItem.ai_status.in_(("pending", "waiting_quota", "ai_unavailable")),
                RegulatoryItem.created_at >= utcnow() - timedelta(days=14),
            )
            .order_by(RegulatoryItem.created_at.desc())
            .limit(200)
        )
    )
    for item_id in ids:
        regulatory_service.enqueue_ai(item_id)
    return len(ids), len(ids)


def crawl_signal_source(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import signal_crawl_service

    source = _source_for(db, run)
    return signal_crawl_service.crawl_signal_source(db, source, run) if source else (0, 0)


def requeue_signal_ai(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from datetime import timedelta

    from app.models.accounts import M9_SIGNAL_TYPES, Signal
    from app.services import signal_service

    ids = list(
        db.scalars(
            select(Signal.id)
            .where(
                Signal.signal_type.in_(M9_SIGNAL_TYPES),
                Signal.ai_status.in_(("pending", "waiting_quota", "ai_unavailable")),
                Signal.created_at >= utcnow() - timedelta(days=14),
            )
            .order_by(Signal.created_at.desc())
            .limit(200)
        )
    )
    for signal_id in ids:
        signal_service.enqueue_ai(signal_id)
    return len(ids), len(ids)


def website_check(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import website_service

    return website_service.run_all(db, run)


def warmth_recalc(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import warmth_service

    return warmth_service.recalculate(db)


def task_overdue(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import pipeline_service

    return pipeline_service.notify_overdue(db)


def mailbox_poll(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import mailbox_service

    return mailbox_service.poll_all(db)


def proposal_sla_check(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import proposal_service

    result = proposal_service.check_sla(db)
    return result["alerts"] + result["breaches"], result["breaches"]


def requeue_inquiry_briefs(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from datetime import timedelta

    from app.models.assist import Inquiry
    from app.services import inquiry_service

    ids = list(
        db.scalars(
            select(Inquiry.id)
            .where(
                Inquiry.brief_status.in_(("pending", "waiting_quota", "ai_unavailable")),
                Inquiry.received_at >= utcnow() - timedelta(days=7),
            )
            .order_by(Inquiry.received_at.desc())
            .limit(100)
        )
    )
    for inquiry_id in ids:
        inquiry_service.enqueue_brief(inquiry_id)
    return len(ids), len(ids)


def outreach_send(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import outreach_sender

    result = outreach_sender.run_due(db)
    return result["processed"], result["sent"] + result["simulated"]


def outreach_ai_pending(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import content_service, outreach_replies

    replies = outreach_replies.requeue_pending(db)
    drafts = content_service.requeue_pending(db)
    return replies + drafts, replies + drafts


def weekly_digest(db: Session, run: JobRun | None = None) -> tuple[int, int]:
    from app.services import analytics_service

    return analytics_service.send_weekly_digest(db)


JOB_BODIES: dict[str, Callable[[Session, JobRun | None], tuple[int, int]]] = {
    "kb_doc_expiry_check": check_document_expiry,
    "kb_reembed_pending": reembed_pending,
    "tender_crawl": crawl_tender_source,
    "tender_ai_pending": requeue_tender_ai,
    "tender_digest": tender_digest,
    "tender_deadline_reminders": tender_reminders,
    "regulatory_crawl": crawl_regulatory_source,
    "account_list_import": import_account_list,
    "regulatory_ai_pending": requeue_regulatory_ai,
    "signal_crawl": crawl_signal_source,
    "signal_ai_pending": requeue_signal_ai,
    "website_check": website_check,
    "warmth_recalc": warmth_recalc,
    "task_overdue": task_overdue,
    "mailbox_poll": mailbox_poll,
    "proposal_sla_check": proposal_sla_check,
    "inquiry_brief_pending": requeue_inquiry_briefs,
    "outreach_send": outreach_send,
    "outreach_ai_pending": outreach_ai_pending,
    "weekly_digest": weekly_digest,
}


def execute(
    db: Session, job_name: str, run_id: uuid.UUID | None, *, final_attempt: bool = True
) -> JobRun:
    """Run a job body and record the run. Re-raises errors so Celery can retry."""
    run = db.get(JobRun, run_id) if run_id else None
    if run is None:
        run = JobRun(job_name=job_name, status="queued", trigger="schedule")
        db.add(run)
    run.status = "running"
    run.started_at = utcnow()
    run.error = None
    db.commit()
    try:
        found, new = JOB_BODIES[job_name](db, run)
    except Exception as exc:
        db.rollback()
        run.status = "failed" if final_attempt else "retrying"
        run.error = f"{type(exc).__name__}: {exc}"[:4000]
        run.finished_at = utcnow()
        db.commit()
        if final_attempt:
            notification_service.notify_admins(
                db,
                event_type="job_failed",
                title=f"Job failed: {job_name}",
                body=run.error,
                link="/admin/jobs",
                dedupe_key=f"job_failed:{run.id}",
            )
        raise
    run.status = "success"
    run.items_found, run.items_new = found, new
    run.finished_at = utcnow()
    db.commit()
    return run


def job_summaries(db: Session) -> list[dict[str, Any]]:
    schedules = settings_service.get(db, "schedules")
    out = []
    for job in JOBS.values():
        last = db.scalar(
            select(JobRun)
            .where(JobRun.job_name == job.name)
            .order_by(JobRun.created_at.desc())
            .limit(1)
        )
        failures = (
            db.scalar(
                select(func.count())
                .select_from(JobRun)
                .where(JobRun.job_name == job.name, JobRun.status == "failed")
            )
            or 0
        )
        out.append(
            {
                "name": job.name,
                "description": job.description,
                "schedule": "per source"
                if job.per_source
                else schedules.get(job.schedule_key)
                if job.schedule_key
                else None,
                "queue": job.queue,
                "last_run": last,
                "failed_runs": failures,
            }
        )
    return out
