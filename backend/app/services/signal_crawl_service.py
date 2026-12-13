"""Crawl one signal source (SG-01, SG-02): store each new item once and queue its AI score.

Source health is recorded exactly as for tender sources (TR-14).
"""

import asyncio
import logging
import uuid

from sqlalchemy.orm import Session

from app.adapters.base import BaseAdapter, ListItem
from app.core.db import utcnow
from app.models.core import JobRun, Source
from app.services import signal_service
from app.services.crawl_service import build_adapter, record_failure, record_success

log = logging.getLogger(__name__)


async def _collect(
    db: Session, source: Source, adapter: BaseAdapter, errors: list[str]
) -> tuple[int, list[uuid.UUID]]:
    items = await adapter.fetch_list(None)
    new_ids: list[uuid.UUID] = []
    for item in items:
        try:
            signal_id = await _store(db, source, adapter, item)
            if signal_id:
                new_ids.append(signal_id)
        except Exception as exc:  # one bad item must not stop the run
            db.rollback()
            log.warning("signal_item_failed", extra={"url": item.url}, exc_info=True)
            errors.append(f"{item.url}: {type(exc).__name__}: {exc}")
    if items and len(errors) == len(items):
        raise RuntimeError(f"Every listed item failed; first error: {errors[0]}")
    return len(items), new_ids


async def _store(
    db: Session, source: Source, adapter: BaseAdapter, item: ListItem
) -> uuid.UUID | None:
    hash_value = signal_service.dedupe_hash(source.adapter_key, item.url, item.title or "")
    if signal_service.find_by_hash(db, hash_value) is not None:
        return None
    parsed = adapter.parse(await adapter.fetch_detail(item))
    fields = parsed.fields
    signal = signal_service.create_signal(
        db,
        signal_type=fields["signal_type"],
        title=fields.get("title") or item.url,
        text=parsed.text,
        url=fields.get("url"),
        published_at=fields.get("published_at"),
        company=fields.get("company"),
        city=fields.get("city"),
        source=source,
        origin=source.adapter_key[:30],
        hash_value=hash_value,
    )
    return signal.id


def crawl_signal_source(
    db: Session, source: Source, run: JobRun | None = None, adapter: BaseAdapter | None = None
) -> tuple[int, int]:
    source.last_run_at = utcnow()
    db.commit()
    errors: list[str] = []
    try:
        found, new_ids = asyncio.run(_collect(db, source, adapter or build_adapter(source), errors))
    except Exception as exc:
        db.rollback()
        record_failure(db, source, f"{type(exc).__name__}: {exc}", run)
        raise
    record_success(db, source, found, errors)
    for signal_id in new_ids:
        signal_service.enqueue_ai(signal_id)
    return found, len(new_ids)
