"""Source registry (TR-01, RW-01, RW-07, AM-02) and health (TR-14). Each source names an
adapter and its config; regulatory sources also carry the sectors and account types they affect.
"""

import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.base import load_adapters
from app.core.errors import AppError, Conflict, NotFound
from app.models.core import JobRun, Source
from app.services import job_service, sector_service

_CRON = re.compile(r"^\S+\s+\S+\s+\S+\s+\S+\s+\S+$")
MIN_RATE_LIMIT = 3
GENERIC_ADAPTERS = (
    "generic_table",
    "generic_regulatory",
    "generic_account_list",
    "generic_signal_list",
    "generic_rss",
)
# Default schedules per module. Tenders: D-78. Regulators publish less often: daily (RW-02).
DEFAULT_SCHEDULES = {
    "tender": "0 9-18 * * 1-6; 0 6,14 * * 0",
    "regulatory": "0 7 * * *",
    "account_list": "0 5 * * 1",
    "signal": "0 8,16 * * *",
}
# Each module runs its own crawl job.
CRAWL_JOBS = {
    "tender": "tender_crawl",
    "regulatory": "regulatory_crawl",
    "account_list": "account_list_import",
    "signal": "signal_crawl",
}


def cron_parts(expr: str) -> list[str]:
    """A schedule may hold several 5-field cron expressions separated by ';' (D-78)."""
    return [p.strip() for p in (expr or "").split(";") if p.strip()]


def adapter_catalog() -> list[dict[str, Any]]:
    return [
        {"key": cls.key, "module": cls.module, "name": cls.name, "config_help": cls.config_help}
        for cls in sorted(load_adapters().values(), key=lambda c: c.key)
    ]


def _validate(data: dict[str, Any]) -> None:
    if "adapter_key" in data:
        cls = load_adapters().get(data["adapter_key"])
        if cls is None:
            raise AppError(f"Unknown adapter '{data['adapter_key']}'", code="unknown_adapter")
        if data.get("module") and data["module"] != cls.module:
            raise AppError("Module does not match the adapter", code="validation_error")
        if cls.key == "generic_rss" and not (data.get("config") or {}).get("feed_url"):
            raise AppError("The feed adapter needs config.feed_url", code="validation_error")
        if cls.key in GENERIC_ADAPTERS and cls.key != "generic_rss":
            cfg = data.get("config") or {}
            if not cfg.get("row_selector") or not cfg.get("fields"):
                raise AppError(
                    "A generic adapter needs config.row_selector and config.fields",
                    code="validation_error",
                )
    if "schedule_cron" in data:
        parts = cron_parts(data["schedule_cron"] or "")
        if not parts or not all(_CRON.match(p) for p in parts):
            raise AppError(
                "schedule_cron needs 5 fields per expression, e.g. '0 9-18 * * 1-6; 0 6,14 * * 0'",
                code="validation_error",
            )
    if "rate_limit_seconds" in data and int(data["rate_limit_seconds"]) < MIN_RATE_LIMIT:
        raise AppError(
            f"rate_limit_seconds must be at least {MIN_RATE_LIMIT} (NFR-05)",
            code="validation_error",
        )


def list_sources(db: Session, module: str | None = None) -> list[Source]:
    q = select(Source).order_by(Source.module, Source.name)
    if module:
        q = q.where(Source.module == module)
    return list(db.scalars(q))


def get_source(db: Session, source_id: uuid.UUID) -> Source:
    source = db.get(Source, source_id)
    if source is None:
        raise NotFound("Source not found")
    return source


def _check_tags(db: Session, data: dict[str, Any]) -> None:
    for slug in data.get("account_type_slugs") or []:
        if sector_service.account_type_by_slug(db, slug) is None:
            raise AppError(f"Unknown account type '{slug}'", code="unknown_account_type")


def create_source(db: Session, data: dict[str, Any]) -> Source:
    data = dict(data)
    sectors = data.pop("sectors", None) or []
    cls = load_adapters().get(data.get("adapter_key", ""))
    if cls is not None:
        data.setdefault("module", cls.module)
    if not data.get("schedule_cron"):
        data["schedule_cron"] = DEFAULT_SCHEDULES.get(data.get("module", "tender"), "0 7 * * *")
    _validate(data)
    _check_tags(db, data)
    assert cls is not None
    # The adapter_key column is unique: a second source for a generic adapter gets a suffix.
    key = data["adapter_key"]
    if db.scalar(select(Source.id).where(Source.adapter_key == key)):
        if key not in GENERIC_ADAPTERS:
            raise Conflict(f"A source for adapter '{key}' already exists")
        n = 2
        while db.scalar(select(Source.id).where(Source.adapter_key == f"{key}:{n}")):
            n += 1
        data["adapter_key"] = f"{key}:{n}"
    source = Source(**data)
    db.add(source)
    db.flush()
    sector_service.set_sectors(db, "source", source.id, sectors)
    db.commit()
    return source


def update_source(db: Session, source: Source, changes: dict[str, Any]) -> Source:
    changes = dict(changes)
    sectors = changes.pop("sectors", None)
    check = dict(changes)
    base_key = source.adapter_key.split(":", 1)[0]
    if "config" in check and base_key in GENERIC_ADAPTERS:
        check["adapter_key"] = base_key
    _validate(check)
    _check_tags(db, changes)
    for key, value in changes.items():
        setattr(source, key, value)
    if sectors is not None:
        sector_service.set_sectors(db, "source", source.id, sectors)
    db.commit()
    return source


def run_now(db: Session, source: Source) -> JobRun:
    if not source.enabled:
        raise AppError("Enable the source before running it", code="source_disabled")
    job = CRAWL_JOBS.get(source.module)
    if job is None:
        raise AppError(f"Sources of type '{source.module}' cannot be run", code="validation_error")
    return job_service.start_run(
        db, job, trigger="manual", params={"source_id": str(source.id)}, source=source
    )


def health(source: Source) -> str:
    """ok | empty | failed | never | disabled (TR-14)."""
    if not source.enabled:
        return "disabled"
    if source.last_status == "failed":
        return "failed"
    if source.last_status == "empty" or (source.consecutive_empty_runs or 0) > 0:
        return "empty"
    if source.last_run_at is None:
        return "never"
    return "ok"
