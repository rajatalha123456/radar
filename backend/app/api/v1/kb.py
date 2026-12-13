"""Knowledge base API (KB-01..KB-08)."""

import json
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from app.api.deps import DB, Paging, require
from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.core.permissions import Area, Level
from app.models.core import User
from app.models.kb import KBItem, RateCard
from app.schemas.common import Page
from app.schemas.kb import (
    KBItemCreate,
    KBItemOut,
    KBItemUpdate,
    KBType,
    RateCardIn,
    RateCardOut,
    SearchOut,
)
from app.services import kb_service, sector_service, settings_service

router = APIRouter(prefix="/kb", tags=["knowledge-base"])

Reader = Annotated[User, Depends(require(Area.KNOWLEDGE_BASE, Level.R))]
Writer = Annotated[User, Depends(require(Area.KNOWLEDGE_BASE, Level.W))]

_SORTS = {
    "title": KBItem.title,
    "updated_at": KBItem.updated_at,
    "expiry_date": KBItem.expiry_date,
    "type": KBItem.type,
}


@router.get("/items", response_model=Page[KBItemOut])
def list_items(
    _: Reader, db: DB, paging: Paging, type: KBType | None = None, sector: str | None = None
) -> Page[KBItemOut]:
    q = select(KBItem).where(KBItem.deleted_at.is_(None))
    if type:
        q = q.where(KBItem.type == type)
    if sector:
        q = q.where(sector_service.has_sector("kb_item", KBItem.id, sector))
    if paging.q:
        like = f"%{paging.q}%"
        q = q.where(or_(KBItem.title.ilike(like), KBItem.body.ilike(like)))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    sort_key = (paging.sort or "-updated_at").lstrip("-")
    col = _SORTS.get(sort_key, KBItem.updated_at)
    order = col.desc() if (paging.sort or "-updated_at").startswith("-") else col.asc()
    rows = list(db.scalars(q.order_by(order).offset(paging.offset).limit(paging.page_size)))
    sector_service.attach(db, "kb_item", rows)
    return Page(
        items=[KBItemOut.model_validate(i) for i in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/items", response_model=KBItemOut, status_code=201)
def create_item(body: KBItemCreate, user: Writer, db: DB) -> KBItemOut:
    return _out(db, kb_service.create_item(db, body.model_dump(), user.id))


def _out(db: DB, item: KBItem) -> KBItemOut:
    sector_service.attach(db, "kb_item", [item])
    return KBItemOut.model_validate(item)


@router.post("/items/upload", response_model=KBItemOut, status_code=201)
def upload_item(
    user: Writer,
    db: DB,
    file: Annotated[UploadFile, File()],
    type: Annotated[KBType, Form()] = "text_block",
    metadata: Annotated[
        str | None, Form(description="JSON object with KBItemCreate fields")
    ] = None,
) -> KBItemOut:
    """KB-08: upload a PDF or DOCX; its text is extracted and the item embedded."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise AppError("File too large", code="file_too_large", status_code=413)
    try:
        fields = json.loads(metadata) if metadata else {}
        fields.setdefault("title", file.filename or "Uploaded document")
        validated = KBItemCreate(type=type, **fields).model_dump()
    except (json.JSONDecodeError, TypeError, ValidationError) as exc:
        raise AppError(
            "Invalid metadata", code="validation_error", details={"error": str(exc)[:500]}
        ) from exc
    item = kb_service.upload_item(db, data, file.filename or "upload", validated, user.id)
    return _out(db, item)


@router.get("/search", response_model=SearchOut)
def search(
    _: Reader,
    db: DB,
    q: Annotated[str, Query(min_length=2, max_length=500)],
    sector: str | None = None,
    type: Annotated[list[KBType] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=20)] = kb_service.SEARCH_LIMIT,
) -> SearchOut:
    result = kb_service.search(
        db, q, sector=sector, types=list(type) if type else None, limit=limit
    )
    return SearchOut.model_validate(result, from_attributes=True)


@router.get("/expiring", response_model=list[KBItemOut])
def expiring(
    _: Reader, db: DB, days: Annotated[int | None, Query(ge=0, le=365)] = None
) -> list[KBItemOut]:
    """KB-04: company documents expiring within N days (default from settings)."""
    within = (
        days
        if days is not None
        else int(settings_service.get(db, "thresholds")["kb_doc_expiry_alert_days"])
    )
    return [_out(db, i) for i in kb_service.expiring_documents(db, within, date.today())]


@router.get("/items/{item_id}", response_model=KBItemOut)
def get_item(item_id: uuid.UUID, _: Reader, db: DB) -> KBItemOut:
    return _out(db, kb_service.get_item(db, item_id))


@router.patch("/items/{item_id}", response_model=KBItemOut)
def update_item(item_id: uuid.UUID, body: KBItemUpdate, _: Writer, db: DB) -> KBItemOut:
    item = kb_service.get_item(db, item_id)
    changes = body.model_dump(exclude_unset=True)
    issue = changes.get("issue_date", item.issue_date)
    expiry = changes.get("expiry_date", item.expiry_date)
    if issue and expiry and expiry < issue:
        raise AppError("expiry_date is before issue_date", code="validation_error")
    return _out(db, kb_service.update_item(db, item, changes))


@router.delete("/items/{item_id}", status_code=204)
def delete_item(item_id: uuid.UUID, _: Writer, db: DB) -> None:
    kb_service.delete_item(db, kb_service.get_item(db, item_id))


@router.post("/items/{item_id}/reembed", response_model=KBItemOut)
def reembed(item_id: uuid.UUID, _: Writer, db: DB) -> KBItemOut:
    item = kb_service.get_item(db, item_id)
    item.embedding_status = "pending"
    db.commit()
    kb_service.enqueue_embedding(item.id)
    return _out(db, item)


# ----------------------------------------------------------------- rate card (KB-06)
@router.get("/rate-card", response_model=list[RateCardOut])
def list_rate_card(_: Reader, db: DB) -> list[RateCardOut]:
    return [
        RateCardOut.model_validate(r) for r in db.scalars(select(RateCard).order_by(RateCard.role))
    ]


@router.post("/rate-card", response_model=RateCardOut, status_code=201)
def create_rate(body: RateCardIn, _: Writer, db: DB) -> RateCardOut:
    if db.scalar(select(RateCard.id).where(RateCard.role == body.role)):
        raise Conflict("This role already has a rate")
    row = RateCard(**body.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return RateCardOut.model_validate(row)


@router.patch("/rate-card/{rate_id}", response_model=RateCardOut)
def update_rate(rate_id: uuid.UUID, body: RateCardIn, _: Writer, db: DB) -> RateCardOut:
    row = db.get(RateCard, rate_id)
    if row is None:
        raise NotFound("Rate not found")
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    db.commit()
    db.refresh(row)
    return RateCardOut.model_validate(row)


@router.delete("/rate-card/{rate_id}", status_code=204)
def delete_rate(rate_id: uuid.UUID, _: Writer, db: DB) -> None:
    row = db.get(RateCard, rate_id)
    if row is None:
        raise NotFound("Rate not found")
    db.delete(row)
    db.commit()
