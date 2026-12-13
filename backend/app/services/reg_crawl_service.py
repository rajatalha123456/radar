"""Crawl one regulatory source (RW-01, RW-02, RW-07) and import account lists (AM-02).

Regulatory: each new notice is stored once (source + URL), its first document is downloaded
and its text extracted (OCR for scans), the source's sectors are inherited, and the AI summary
is queued. Source health is recorded exactly as for tender sources (TR-14).

Account lists: each listed organisation becomes an account (or fills an existing one) with
the source's account type and sectors.
"""

import asyncio
import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.base import BaseAdapter, ListItem
from app.adapters.http import FetchError
from app.core.db import utcnow
from app.core.errors import AppError
from app.models.core import JobRun, Source
from app.models.regulatory import RegulatoryItem
from app.services import (
    account_service,
    file_service,
    product_service,
    regulatory_service,
    sector_service,
    settings_service,
)
from app.services.crawl_service import _filename, build_adapter, record_failure, record_success
from app.services.text_extraction import extract_text

log = logging.getLogger(__name__)

MAX_DOCUMENTS = 2
# Notices are sometimes posted with an older date: look back a week on each run.
SINCE_OVERLAP = timedelta(days=7)


class RegulatoryCrawler:
    def __init__(self, db: Session, source: Source, adapter: BaseAdapter) -> None:
        self.db = db
        self.source = source
        self.adapter = adapter
        cfg = settings_service.get(db, "tender_radar")
        self.max_pages = int(cfg.get("max_document_pages", 20))
        self.errors: list[str] = []
        self.new_ids: list[uuid.UUID] = []

    async def run(self) -> tuple[int, int]:
        last = self.source.last_success_at
        since = last - SINCE_OVERLAP if last else None
        items = await self.adapter.fetch_list(since)
        for item in items:
            try:
                await self._handle(item)
            except Exception as exc:  # one bad notice must not stop the run
                self.db.rollback()
                log.warning("regulatory_item_failed", extra={"url": item.url}, exc_info=True)
                self.errors.append(f"{item.url}: {type(exc).__name__}: {exc}")
        if items and len(self.errors) == len(items):
            raise RuntimeError(f"Every listed notice failed; first error: {self.errors[0]}")
        return len(items), len(self.new_ids)

    def _hash(self, item: ListItem) -> str:
        return regulatory_service.dedupe_hash(
            self.source.adapter_key, item.url, item.external_ref, item.title or ""
        )

    async def _handle(self, item: ListItem) -> None:
        hash_value = self._hash(item)
        if regulatory_service.find_by_hash(self.db, hash_value) is not None:
            return
        raw = await self.adapter.fetch_detail(item)
        parsed = self.adapter.parse(raw)
        reg = regulatory_service.create_item(
            self.db,
            fields=parsed.fields,
            raw_text=parsed.text,
            source=self.source,
            hash_value=hash_value,
            origin=self.source.adapter_key,
        )
        await self._download(reg, parsed.attachments)
        self.db.commit()
        self.new_ids.append(reg.id)

    async def _download(self, reg: RegulatoryItem, attachments: list[Any]) -> None:
        texts = [reg.raw_text] if reg.raw_text else []
        for att in attachments[:MAX_DOCUMENTS]:
            try:
                res = await self.adapter.fetcher.get(att.url, cache=False)
                name = att.name or att.url.rsplit("/", 1)[-1] or "document"
                stored = file_service.save_upload(self.db, res.content, _filename(name, res))
            except (FetchError, AppError) as exc:
                self.errors.append(f"{reg.title[:80]}: document {att.url}: {exc}")
                continue
            extracted = extract_text(res.content, stored.mime_type, max_pages=self.max_pages)
            stored.extracted_text = extracted.text
            stored.ocr_used = extracted.ocr_used
            if reg.file_id is None:
                reg.file_id = stored.id  # RW-02: the original document is kept
            if extracted.text.strip():
                texts.append(f"--- {stored.original_name} ---\n{extracted.text}")
        reg.raw_text = "\n\n".join(texts)


def crawl_regulatory_source(
    db: Session, source: Source, run: JobRun | None = None, adapter: BaseAdapter | None = None
) -> tuple[int, int]:
    source.last_run_at = utcnow()
    db.commit()
    crawler = RegulatoryCrawler(db, source, adapter or build_adapter(source))
    try:
        found, new = asyncio.run(crawler.run())
    except Exception as exc:
        db.rollback()
        record_failure(db, source, f"{type(exc).__name__}: {exc}", run)
        raise
    record_success(db, source, found, crawler.errors)
    for item_id in crawler.new_ids:
        regulatory_service.enqueue_ai(item_id)
    return found, new


# ------------------------------------------------------------------ account lists (AM-02)
async def _fetch_accounts(adapter: BaseAdapter) -> list[dict[str, Any]]:
    items = await adapter.fetch_list(None)
    out = []
    for item in items:
        parsed = adapter.parse(await adapter.fetch_detail(item))
        out.append(parsed.fields)
    return out


def import_account_list(
    db: Session, source: Source, run: JobRun | None = None, adapter: BaseAdapter | None = None
) -> tuple[int, int]:
    """Create or fill accounts from a public list; returns (rows found, accounts created)."""
    source.last_run_at = utcnow()
    db.commit()
    adapter = adapter or build_adapter(source)
    try:
        rows = asyncio.run(_fetch_accounts(adapter))
    except Exception as exc:
        db.rollback()
        record_failure(db, source, f"{type(exc).__name__}: {exc}", run)
        raise
    default_type = (source.account_type_slugs or ["other"])[0]
    sectors = sector_service.get_sectors(db, "source", source.id)
    regulator = (source.config or {}).get("regulator")
    product_id = product_service.directory_product_id(db, source)
    created = 0
    errors: list[str] = []
    for row in rows:
        try:
            existing = account_service.find_by_name(db, row["name"])
            type_slug = default_type
            if row.get("type"):
                t = sector_service.resolve_account_type(db, row["type"])
                type_slug = t.slug if t else default_type
            account = account_service.find_or_create(
                db,
                row["name"],
                city=row.get("city"),
                origin=source.adapter_key,
                type_slug=type_slug,
                regulator=regulator,
            )
            if existing is None:
                created += 1
            for key in ("website", "city"):
                if row.get(key) and not getattr(account, key):
                    setattr(account, key, row[key][:300])
            if regulator and not account.regulator:
                account.regulator = regulator
            sector_service.add_sectors(db, "account", account.id, sectors, "source")
            if product_id:  # PL-02: a directory source can feed a product's lead list
                product_service.add_directory_lead(db, product_id, account)
            db.commit()
        except Exception as exc:
            db.rollback()
            errors.append(f"{row.get('name')}: {type(exc).__name__}: {exc}")
    record_success(db, source, len(rows), errors)
    return len(rows), created
