"""Celery application: queues `default` and `ai`, beat schedule from settings (Asia/Karachi)."""

import logging

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings
from app.core.logging import configure_logging

log = logging.getLogger(__name__)
settings = get_settings()

celery_app = Celery(
    "novu_deal_radar",
    broker=settings.broker_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    timezone=settings.app_timezone,
    enable_utc=True,
    task_default_queue="default",
    task_routes={
        "app.workers.tasks.embed_kb_item": {"queue": "ai"},
        "app.workers.tasks.run_ai_task": {"queue": "ai"},
        "app.workers.tasks.process_tender": {"queue": "ai"},
        "app.workers.tasks.assess_go_no_go": {"queue": "ai"},
        "app.workers.tasks.process_regulatory_item": {"queue": "ai"},
        "app.workers.tasks.suggest_next_action": {"queue": "ai"},
        "app.workers.tasks.process_signal": {"queue": "ai"},
        "app.workers.tasks.process_inquiry_brief": {"queue": "ai"},
        "app.workers.tasks.transcribe_meeting": {"queue": "ai"},
        "app.workers.tasks.meeting_notes": {"queue": "ai"},
        "app.workers.tasks.proposal_draft": {"queue": "ai"},
        "app.workers.tasks.classify_reply": {"queue": "ai"},
        "app.workers.tasks.content_draft": {"queue": "ai"},
    },
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    result_expires=24 * 3600,
    broker_connection_retry_on_startup=True,
)


def _crontab(expr: str) -> crontab:
    minute, hour, day_of_month, month_of_year, day_of_week = expr.split()
    return crontab(
        minute=minute,
        hour=hour,
        day_of_month=day_of_month,
        month_of_year=month_of_year,
        day_of_week=day_of_week,
    )


def build_beat_schedule() -> dict[str, dict[str, object]]:
    """Schedules are settings (CORE-03). Beat reads them at start-up; restart beat to apply."""
    from app.core.db import get_sessionmaker
    from app.services import job_service, settings_service, source_service

    sources: list[tuple[str, str, str, str]] = []
    try:
        with get_sessionmaker()() as db:
            schedules = settings_service.get(db, "schedules")
            sources = [
                (str(s.id), s.adapter_key, s.schedule_cron, s.module)
                for s in source_service.list_sources(db)
                if s.enabled and s.schedule_cron and s.module in source_service.CRAWL_JOBS
            ]
    except Exception:  # database not reachable yet: use code defaults
        log.warning("beat_schedule_defaults")
        schedules = settings_service.DEFAULTS["schedules"]
    schedule: dict[str, dict[str, object]] = {}
    for job in job_service.JOBS.values():
        if job.schedule_key and schedules.get(job.schedule_key):
            schedule[job.name] = {
                "task": "app.workers.tasks.run_job",
                "schedule": _crontab(schedules[job.schedule_key]),
                "args": [job.name, None],
                "options": {"queue": job.queue},
            }
    # TR-02 / RW-02: each enabled source runs on its own schedule. A schedule may list several
    # cron expressions separated by ";" (D-78: hourly in office hours, twice a day on Sundays).
    for source_id, adapter_key, cron, module in sources:
        job_name = source_service.CRAWL_JOBS[module]
        for i, part in enumerate(source_service.cron_parts(cron)):
            schedule[f"{job_name}:{adapter_key}:{i}"] = {
                "task": "app.workers.tasks.run_job",
                "schedule": _crontab(part),
                "args": [job_name, None, {"source_id": source_id}],
                "options": {"queue": "default"},
            }
    return schedule


@celery_app.on_after_configure.connect
def _setup(sender: Celery, **_: object) -> None:
    configure_logging()
    for name, entry in build_beat_schedule().items():
        sender.add_periodic_task(
            entry["schedule"],
            sender.signature(str(entry["task"]), args=entry["args"], options=entry["options"]),
            name=name,
        )
