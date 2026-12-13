"""Knowledge base service (KB-01..KB-08): items, upload, chunking, embeddings, semantic search."""

import hashlib
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.core.db import utcnow
from app.core.errors import NotFound
from app.models.core import User
from app.models.kb import KBChunk, KBItem
from app.services import file_service, sector_service, text_extraction
from app.services.chunking import chunk_text

log = logging.getLogger(__name__)

SEARCH_LIMIT = 8


def _enqueue_default(item_id: uuid.UUID) -> None:
    from app.workers.tasks import embed_kb_item

    embed_kb_item.delay(str(item_id))


# Replaced in tests so embedding runs inline.
enqueue_embedding: Callable[[uuid.UUID], None] = _enqueue_default


def item_text(item: KBItem, sectors: list[str] | None = None) -> str:
    """The text that is chunked and embedded for an item (sector names included, D-28)."""
    lines = [f"{item.type.replace('_', ' ').title()}: {item.title}"]
    if sectors:
        lines.append("Sectors: " + ", ".join(sectors))
    if item.technologies:
        lines.append("Technologies: " + ", ".join(item.technologies))
    if item.keywords:
        lines.append("Keywords: " + ", ".join(item.keywords))
    for key, value in (item.attributes or {}).items():
        if value in (None, "", [], {}):
            continue
        rendered = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        lines.append(f"{key.replace('_', ' ').capitalize()}: {rendered}")
    if item.body:
        lines.append("")
        lines.append(item.body)
    return "\n".join(lines)


def sector_names(db: Session, item: KBItem) -> list[str]:
    found = sector_service.by_slug(db, sector_service.get_sectors(db, "kb_item", item.id))
    return sorted(s.name for s in found.values())


def content_hash(item: KBItem, sectors: list[str] | None = None) -> str:
    return hashlib.sha256(item_text(item, sectors).encode()).hexdigest()


def get_item(db: Session, item_id: uuid.UUID) -> KBItem:
    item = db.get(KBItem, item_id)
    if item is None or item.deleted_at is not None:
        raise NotFound("Knowledge base item not found")
    return item


def create_item(db: Session, data: dict[str, Any], owner_id: uuid.UUID | None) -> KBItem:
    data = dict(data)
    sectors = data.pop("sectors", None) or []
    item = KBItem(owner_id=owner_id, **data)
    item.embedding_status = "pending"
    db.add(item)
    db.flush()
    sector_service.set_sectors(db, "kb_item", item.id, sectors)
    item.content_hash = content_hash(item, sector_names(db, item))
    db.commit()
    enqueue_embedding(item.id)
    return item


def update_item(db: Session, item: KBItem, changes: dict[str, Any]) -> KBItem:
    changes = dict(changes)
    sectors = changes.pop("sectors", None)
    for key, value in changes.items():
        setattr(item, key, value)
    if sectors is not None:
        sector_service.set_sectors(db, "kb_item", item.id, sectors)
    new_hash = content_hash(item, sector_names(db, item))
    changed = new_hash != item.content_hash
    if changed:  # KB-07: re-embed on change
        item.content_hash = new_hash
        item.embedding_status = "pending"
    db.commit()
    if changed:
        enqueue_embedding(item.id)
    return item


def delete_item(db: Session, item: KBItem) -> None:
    item.deleted_at = utcnow()
    db.execute(delete(KBChunk).where(KBChunk.kb_item_id == item.id))
    db.commit()


def upload_item(
    db: Session, data: bytes, filename: str, fields: dict[str, Any], owner_id: uuid.UUID | None
) -> KBItem:
    stored = file_service.save_upload(db, data, filename)
    extracted = text_extraction.extract_text(data, stored.mime_type)
    stored.extracted_text = extracted.text
    stored.ocr_used = extracted.ocr_used
    fields = dict(fields)
    fields.setdefault("title", stored.original_name)
    body = fields.pop("body", "") or ""
    fields["body"] = f"{body}\n\n{extracted.text}".strip() if body else extracted.text
    fields["file_id"] = stored.id
    return create_item(db, fields, owner_id)


def known_names(db: Session) -> list[str]:
    """Person names to redact before sending internal text to AI: users and, from Phase 2,
    contacts (D-24)."""
    from app.services import contact_service

    return list(db.scalars(select(User.name))) + contact_service.known_names(db)


def embed_item(db: Session, item_id: uuid.UUID, llm: LLMService | None = None) -> str:
    """(Re)build chunks and embeddings for one item. Returns the new embedding_status.

    Raises QuotaExhausted / QuotaWait so the Celery task can re-queue itself.
    """
    item = db.get(KBItem, item_id)
    if item is None or item.deleted_at is not None:
        return "deleted"
    texts = chunk_text(item_text(item, sector_names(db, item)))
    llm = llm or LLMService(db)
    try:
        vectors = (
            llm.embed(
                texts,
                task_type="RETRIEVAL_DOCUMENT",
                data_level="internal",
                known_names=known_names(db),
            )
            if texts
            else []
        )
    except (QuotaExhausted, QuotaWait):
        item.embedding_status = "waiting_quota"
        db.commit()
        raise
    except AIUnavailable as exc:
        log.warning("kb_embedding_unavailable", extra={"item": str(item_id), "error": str(exc)})
        item.embedding_status = "failed"
        db.commit()
        return item.embedding_status

    db.execute(delete(KBChunk).where(KBChunk.kb_item_id == item.id))
    db.add_all(
        KBChunk(kb_item_id=item.id, chunk_index=i, text=t, embedding=v)
        for i, (t, v) in enumerate(zip(texts, vectors, strict=True))
    )
    item.embedding_status = "ok"
    db.commit()
    return item.embedding_status


@dataclass
class SearchHit:
    chunk_id: str  # "kb:<item>:<chunk_index>", cited by AI outputs (Section 7, rule 9)
    item_id: uuid.UUID
    title: str
    type: str
    sectors: list[str]
    text: str
    score: float


@dataclass
class SearchResult:
    mode: str  # semantic | keyword
    hits: list[SearchHit]
    note: str | None = None


def _base_query(sector: str | None, types: list[str] | None) -> Select[Any]:
    q: Any = (
        select(KBChunk, KBItem)
        .join(KBItem, KBItem.id == KBChunk.kb_item_id)
        .where(KBItem.deleted_at.is_(None))
    )
    if sector:
        q = q.where(sector_service.has_sector("kb_item", KBItem.id, sector))
    if types:
        q = q.where(KBItem.type.in_(types))
    return q


def search(
    db: Session,
    query: str,
    *,
    sector: str | None = None,
    types: list[str] | None = None,
    limit: int = SEARCH_LIMIT,
    llm: LLMService | None = None,
) -> SearchResult:
    """Semantic search by vector similarity; keyword fallback when AI is unavailable."""
    note: str | None = None
    try:
        llm = llm or LLMService(db)
        vector = llm.embed(
            [query], task_type="RETRIEVAL_QUERY", data_level="internal", known_names=known_names(db)
        )[0]
        distance = KBChunk.embedding.cosine_distance(vector)
        rows = db.execute(
            _base_query(sector, types)
            .add_columns(distance.label("distance"))
            .where(KBChunk.embedding.is_not(None))
            .order_by(distance)
            .limit(limit)
        ).all()
        hits = [_hit(chunk, item, 1.0 - float(dist)) for chunk, item, dist in rows]
        return SearchResult("semantic", _with_sectors(db, hits))
    except (AIUnavailable, QuotaExhausted, QuotaWait) as exc:
        note = f"Semantic search unavailable ({exc}); showing keyword matches."

    # Keyword fallback searches items directly, so items never embedded are still found.
    terms = [t for t in query.split() if len(t) > 1][:8]
    item_q = select(KBItem).where(KBItem.deleted_at.is_(None))
    if sector:
        item_q = item_q.where(sector_service.has_sector("kb_item", KBItem.id, sector))
    if types:
        item_q = item_q.where(KBItem.type.in_(types))
    for t in terms:
        item_q = item_q.where(
            or_(
                KBItem.title.ilike(f"%{t}%"),
                KBItem.body.ilike(f"%{t}%"),
                func.array_to_string(KBItem.keywords, " ").ilike(f"%{t}%"),
            )
        )
    items = db.scalars(item_q.order_by(KBItem.updated_at.desc()).limit(limit)).all()
    hits = [
        SearchHit(
            chunk_id=f"kb:{i.id}:0",
            item_id=i.id,
            title=i.title,
            type=i.type,
            sectors=[],
            text=(i.body or "")[:600],
            score=0.0,
        )
        for i in items
    ]
    return SearchResult("keyword", _with_sectors(db, hits), note)


def _with_sectors(db: Session, hits: list[SearchHit]) -> list[SearchHit]:
    found = sector_service.sectors_map(db, "kb_item", {h.item_id for h in hits})
    for h in hits:
        h.sectors = found.get(h.item_id, [])
    return hits


def _hit(chunk: KBChunk, item: KBItem, score: float) -> SearchHit:
    return SearchHit(
        chunk_id=f"kb:{item.id}:{chunk.chunk_index}",
        item_id=item.id,
        title=item.title,
        type=item.type,
        sectors=[],
        text=chunk.text,
        score=round(score, 4),
    )


def expiring_documents(db: Session, within_days: int, today: date | None = None) -> list[KBItem]:
    """Company documents expiring within N days (KB-04)."""
    today = today or date.today()
    return list(
        db.scalars(
            select(KBItem)
            .where(
                KBItem.type == "company_doc",
                KBItem.deleted_at.is_(None),
                KBItem.expiry_date.is_not(None),
                KBItem.expiry_date <= today + timedelta(days=within_days),
            )
            .order_by(KBItem.expiry_date)
        )
    )
