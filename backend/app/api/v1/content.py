"""Content Studio API (CS-01..CS-03): ideas and drafts, the content calendar, approval and
"published" set by hand. Nothing is ever posted to a social network: approved text is copied.

Permission matrix row "Content Studio": Admin W, Director A, Architect R, BD Executive R,
Bid Coordinator none, Marketing W.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.permissions import Area, Level
from app.models.content import ContentItem
from app.models.core import User
from app.models.kb import KBItem
from app.models.regulatory import RegulatoryItem
from app.schemas.common import Page
from app.schemas.outreach import (
    ContentCreate,
    ContentOut,
    ContentSourceOption,
    ContentUpdate,
    PublishIn,
)
from app.services import content_service

router = APIRouter(prefix="/content", tags=["content"])

Reader = Annotated[User, Depends(require(Area.CONTENT, Level.R))]
Writer = Annotated[User, Depends(require(Area.CONTENT, Level.W))]
Approver = Annotated[User, Depends(require(Area.CONTENT, Level.A))]


def _out(db: DB, item: ContentItem) -> ContentOut:
    return ContentOut(**content_service.item_rows(db, [item])[0])


@router.get("", response_model=Page[ContentOut])
def list_content(
    _: Reader,
    db: DB,
    paging: Paging,
    status: str | None = None,
    type: str | None = None,
) -> Page[ContentOut]:
    q = select(ContentItem)
    if status:
        q = q.where(ContentItem.status == status)
    if type:
        q = q.where(ContentItem.type == type)
    if paging.q:
        q = q.where(ContentItem.title.ilike(f"%{paging.q}%"))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(
        db.scalars(
            q.order_by(ContentItem.updated_at.desc()).offset(paging.offset).limit(paging.page_size)
        )
    )
    return Page(
        items=[ContentOut(**r) for r in content_service.item_rows(db, rows)],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/calendar", response_model=list[ContentOut])
def calendar(
    _: Reader,
    db: DB,
    start: Annotated[date, Query()],
    days: Annotated[int, Query(ge=1, le=120)] = 42,
) -> list[ContentOut]:
    rows = content_service.calendar(db, start, days)
    return [ContentOut(**r) for r in content_service.item_rows(db, rows)]


@router.get("/sources", response_model=list[ContentSourceOption])
def sources(
    _: Reader, db: DB, kind: str = "regulatory", q: str | None = None
) -> list[ContentSourceOption]:
    """Pick-list for drafts: recent regulatory items, case studies (no NDA), products."""
    if kind == "regulatory":
        rq = select(RegulatoryItem).order_by(RegulatoryItem.published_at.desc().nulls_last())
        if q:
            rq = rq.where(RegulatoryItem.title.ilike(f"%{q}%"))
        return [
            ContentSourceOption(id=r.id, title=r.title[:300], kind=kind, detail=r.regulator)
            for r in db.scalars(rq.limit(50))
        ]
    kb_type = {"case_study": "case_study", "product": "product"}.get(kind)
    if kb_type is None:
        return []
    kq = select(KBItem).where(KBItem.type == kb_type, KBItem.deleted_at.is_(None))
    if kb_type == "case_study":
        kq = kq.where(KBItem.is_nda.is_(False))
    if q:
        kq = kq.where(KBItem.title.ilike(f"%{q}%"))
    return [
        ContentSourceOption(id=k.id, title=k.title, kind=kind)
        for k in db.scalars(kq.order_by(KBItem.title).limit(50))
    ]


@router.post("", response_model=ContentOut, status_code=201)
def create_content(body: ContentCreate, user: Writer, db: DB) -> ContentOut:
    item = content_service.create_item(db, body.model_dump(), user)
    db.refresh(item)
    return _out(db, item)


@router.get("/{item_id}", response_model=ContentOut)
def get_content(item_id: uuid.UUID, _: Reader, db: DB) -> ContentOut:
    return _out(db, content_service.get_item(db, item_id))


@router.patch("/{item_id}", response_model=ContentOut)
def update_content(item_id: uuid.UUID, body: ContentUpdate, _: Writer, db: DB) -> ContentOut:
    item = content_service.get_item(db, item_id)
    return _out(db, content_service.update_item(db, item, body.model_dump(exclude_unset=True)))


@router.delete("/{item_id}", status_code=204)
def delete_content(item_id: uuid.UUID, _: Writer, db: DB) -> None:
    content_service.delete_item(db, content_service.get_item(db, item_id))


@router.post("/{item_id}/generate", response_model=ContentOut)
def generate(item_id: uuid.UUID, _: Writer, db: DB) -> ContentOut:
    item = content_service.request_draft(db, content_service.get_item(db, item_id))
    db.refresh(item)
    return _out(db, item)


@router.post("/{item_id}/submit", response_model=ContentOut)
def submit(item_id: uuid.UUID, user: Writer, db: DB) -> ContentOut:
    return _out(db, content_service.submit(db, content_service.get_item(db, item_id), user))


@router.post("/{item_id}/approve", response_model=ContentOut)
def approve(item_id: uuid.UUID, user: Approver, db: DB) -> ContentOut:
    return _out(db, content_service.approve(db, content_service.get_item(db, item_id), user))


@router.post("/{item_id}/published", response_model=ContentOut)
def mark_published(item_id: uuid.UUID, body: PublishIn, user: Writer, db: DB) -> ContentOut:
    item = content_service.get_item(db, item_id)
    return _out(db, content_service.mark_published(db, item, user, body.url, body.published_on))
