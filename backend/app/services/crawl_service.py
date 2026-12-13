"""Crawl one tender source (TR-01..TR-03, TR-11, TR-14).

For each listed tender: deduplicate (TR-02); for a new one fetch its detail, download its
documents and extract their text, with OCR for scanned PDFs (TR-03), link the agency's
account (TR-13) and queue the AI pipeline. For a known one compare the listing with the last
snapshot and apply corrigenda (TR-11). Source health is recorded and the Admin is alerted
when a source fails or returns nothing for 3 runs in a row (TR-14).
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.base import Attachment, BaseAdapter, ListItem, load_adapters
from app.adapters.http import Fetcher, FetchError
from app.core.db import utcnow
from app.core.errors import AppError
from app.models.core import JobRun, Source
from app.models.tenders import Tender
from app.services import file_service, notification_service, settings_service, tender_service
from app.services.text_extraction import extract_text
from app.services.text_match import keyword_regex

__all__ = ["Crawler", "crawl_source", "keyword_regex", "matches_it_keywords"]

log = logging.getLogger(__name__)

EMPTY_RUNS_ALERT = 3
SINCE_OVERLAP = timedelta(days=2)
SNAPSHOT_KEYS = ("title", "closing_at", "corrigenda")


def matches_it_keywords(db: Session, text: str) -> bool:
    pattern = keyword_regex(settings_service.get(db, "tender_radar")["it_keywords"])
    return bool(pattern and pattern.search(text))


def build_adapter(source: Source, fetcher: Fetcher | None = None) -> BaseAdapter:
    adapters = load_adapters()
    # Several generic sources share one adapter: their keys are "generic_table:<n>".
    cls = adapters.get(source.adapter_key.split(":", 1)[0])
    if cls is None:
        raise AppError(f"No adapter registered for '{source.adapter_key}'", code="unknown_adapter")
    config = source.config or {}
    fetcher = fetcher or Fetcher(
        rate_limit_seconds=source.rate_limit_seconds,
        tls_pin_sha256=config.get("tls_pin_sha256"),
    )
    return cls(source.base_url, config, fetcher)


def snapshot(item: ListItem) -> dict[str, Any]:
    closing = item.extra.get("closing_at")
    return {
        "title": item.title,
        "closing_at": closing.isoformat() if isinstance(closing, datetime) else closing,
        "corrigenda": len(item.extra.get("corrigenda") or []),
    }


class Crawler:
    def __init__(self, db: Session, source: Source, adapter: BaseAdapter) -> None:
        self.db = db
        self.source = source
        self.adapter = adapter
        cfg = settings_service.get(db, "tender_radar")
        self.max_pages = int(cfg.get("max_document_pages", 20))
        self.max_attachments = int(cfg.get("max_attachments", 3))
        self.always_download = bool((source.config or {}).get("always_download_documents"))
        self.errors: list[str] = []
        self.new_ids: list[uuid.UUID] = []

    async def run(self) -> tuple[int, int]:
        since = self.source.last_success_at - SINCE_OVERLAP if self.source.last_success_at else None
        items = await self.adapter.fetch_list(since)
        for item in items:
            try:
                await self._handle(item)
            except Exception as exc:  # one bad tender must not stop the run
                self.db.rollback()
                log.warning(
                    "tender_item_failed",
                    extra={"source": self.source.adapter_key, "ref": item.external_ref},
                    exc_info=True,
                )
                self.errors.append(f"{item.external_ref or item.url}: {type(exc).__name__}: {exc}")
        if items and len(self.errors) == len(items):
            raise RuntimeError(f"Every listed tender failed; first error: {self.errors[0]}")
        return len(items), len(self.new_ids)

    def _hash(self, item: ListItem, fields: dict[str, Any] | None = None) -> str:
        fields = fields or {}
        return tender_service.dedupe_hash(
            source_key=self.source.adapter_key,
            external_ref=item.external_ref,
            title=fields.get("title") or item.title,
            agency=fields.get("agency_name") or item.extra.get("agency_name"),
            closing_at=fields.get("closing_at") or item.extra.get("closing_at"),
        )

    async def _handle(self, item: ListItem) -> None:
        existing = tender_service.find_by_hash(self.db, self._hash(item))
        if existing is not None:
            await self._check_changes(existing, item)
            return
        raw = await self.adapter.fetch_detail(item)
        parsed = self.adapter.parse(raw)
        fields = dict(parsed.fields)
        hash_value = self._hash(item, fields)
        if tender_service.find_by_hash(self.db, hash_value) is not None:
            return
        tender = tender_service.create_tender(
            self.db,
            fields=fields,
            raw_text=parsed.text,
            source_id=self.source.id,
            origin=self.source.adapter_key,
            hash_value=hash_value,
            snapshot=snapshot(item),
        )
        want_docs = self.always_download or matches_it_keywords(
            self.db, f"{tender.title}\n{tender.description or ''}\n{parsed.text}"
        )
        if want_docs:
            await self._download(tender, parsed.attachments)
        self.db.commit()
        self.new_ids.append(tender.id)

    async def _download(self, tender: Tender, attachments: list[Attachment]) -> None:
        texts = [tender.raw_text] if tender.raw_text else []
        for att in attachments[: self.max_attachments]:
            try:
                res = await self.adapter.fetcher.get(att.url, cache=False)
                name = att.name or att.url.rsplit("/", 1)[-1] or att.kind
                stored = file_service.save_upload(self.db, res.content, _filename(name, res))
            except (FetchError, AppError) as exc:
                self.errors.append(f"{tender.external_ref}: attachment {att.url}: {exc}")
                continue
            extracted = extract_text(res.content, stored.mime_type, max_pages=self.max_pages)
            stored.extracted_text = extracted.text
            stored.ocr_used = extracted.ocr_used
            tender_service.attach_file(self.db, tender, stored, att.kind, att.url)
            if extracted.text.strip():
                texts.append(f"--- {att.kind}: {stored.original_name} ---\n{extracted.text}")
        tender.raw_text = "\n\n".join(texts)

    async def _check_changes(self, tender: Tender, item: ListItem) -> None:
        new = snapshot(item)
        old = tender.source_snapshot or {}
        if all(old.get(k) == new.get(k) for k in SNAPSHOT_KEYS):
            return
        self.adapter.fetcher.forget(item.url)  # the cached detail page is out of date
        raw = await self.adapter.fetch_detail(item)
        parsed = self.adapter.parse(raw)
        note = None
        if new.get("corrigenda", 0) > old.get("corrigenda", 0):
            note = f"{new['corrigenda'] - old.get('corrigenda', 0)} new corrigendum notice(s)"
            fresh = [a for a in parsed.attachments if a.kind == "corrigendum"]
            await self._download(tender, fresh[-1:])
        tender_service.apply_corrigendum(self.db, tender, parsed.fields, note)
        tender.source_snapshot = new
        self.db.commit()


def _filename(name: str, res: Any) -> str:
    ctype = (res.content_type or "").lower()
    if "." not in name[-6:]:
        if "pdf" in ctype:
            return f"{name}.pdf"
        if "jpeg" in ctype or "jpg" in ctype:
            return f"{name}.jpg"
        if "png" in ctype:
            return f"{name}.png"
    return name


def crawl_source(
    db: Session, source: Source, run: JobRun | None = None, adapter: BaseAdapter | None = None
) -> tuple[int, int]:
    """Run one crawl and update source health. Re-raises failures so the job retries."""
    source.last_run_at = utcnow()
    db.commit()
    crawler = Crawler(db, source, adapter or build_adapter(source))
    try:
        found, new = asyncio.run(crawler.run())
    except Exception as exc:
        db.rollback()
        record_failure(db, source, f"{type(exc).__name__}: {exc}", run)
        raise
    record_success(db, source, found, crawler.errors)
    for tender_id in crawler.new_ids:
        tender_service.enqueue_ai(tender_id)
    return found, new


def record_success(db: Session, source: Source, found: int, errors: list[str]) -> None:
    source.last_error = "; ".join(errors)[:4000] or None
    if found == 0:
        source.consecutive_empty_runs = (source.consecutive_empty_runs or 0) + 1
        source.last_status = "empty"
    else:
        source.consecutive_empty_runs = 0
        source.last_status = "ok"
        source.last_success_at = utcnow()
    db.commit()
    if source.consecutive_empty_runs >= EMPTY_RUNS_ALERT:
        # One alert per empty streak: the key changes only when a new streak starts.
        streak_start = source.last_success_at.isoformat() if source.last_success_at else "never"
        notification_service.notify_admins(
            db,
            event_type="source_health",
            title=f"Source returned no tenders {source.consecutive_empty_runs} times: "
            f"{source.name}",
            body="The site may have changed its layout. Check the adapter and the source page.",
            link="/admin/sources",
            dedupe_key=f"source_empty:{source.id}:{streak_start}",
        )


def record_failure(db: Session, source: Source, error: str, run: JobRun | None) -> None:
    source.last_status = "failed"
    source.last_error = error[:4000]
    db.commit()
    notification_service.notify_admins(
        db,
        event_type="source_health",
        title=f"Source crawl failed: {source.name}",
        body=error[:1000],
        link="/admin/sources",
        dedupe_key=f"source_failed:{source.id}:{run.id if run else utcnow().date().isoformat()}",
    )
