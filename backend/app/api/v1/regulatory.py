"""Regulatory Watch API (RW-02..RW-07). Read: Regulatory R; write: Regulatory W."""

import uuid
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.errors import Conflict
from app.core.permissions import Area, Level
from app.models.core import User
from app.models.regulatory import RegulatoryItem
from app.schemas.common import Page
from app.schemas.regulatory import (
    CalendarEntry,
    ImpactOut,
    LinkAccount,
    RegulatoryCreate,
    RegulatoryListOut,
    RegulatoryOut,
    RegulatoryUpdate,
)
from app.services import account_service, regulatory_service, sector_service

router = APIRouter(prefix="/regulatory", tags=["regulatory"])

Reader = Annotated[User, Depends(require(Area.REGULATORY, Level.R))]
Writer = Annotated[User, Depends(require(Area.REGULATORY, Level.W))]


def _detail(db: DB, item: RegulatoryItem) -> RegulatoryOut:
    sector_service.attach(db, "regulatory_item", [item])
    out = RegulatoryOut.model_validate(item)
    out.sector_tags = sector_service.get_sector_tags(db, "regulatory_item", item.id)
    out.impacts = [ImpactOut(**i) for i in regulatory_service.impacts(db, item)]
    return out


@router.get("", response_model=Page[RegulatoryListOut])
def list_items(
    _: Reader,
    db: DB,
    paging: Paging,
    regulator: str | None = None,
    sector: str | None = None,
    status: str | None = None,
    account_type: str | None = None,
    min_score: int | None = None,
) -> Page[RegulatoryListOut]:
    q = select(RegulatoryItem).where(RegulatoryItem.deleted_at.is_(None))
    if regulator:
        q = q.where(RegulatoryItem.regulator == regulator)
    if sector:
        q = q.where(sector_service.has_sector("regulatory_item", RegulatoryItem.id, sector))
    if status:
        q = q.where(RegulatoryItem.status == status)
    if account_type:
        q = q.where(RegulatoryItem.affected_entity_types.contains([account_type]))
    if min_score is not None:
        q = q.where(RegulatoryItem.opportunity_score >= min_score)
    if paging.q:
        q = q.where(regulatory_service.search_filter(paging.q))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    order = (
        RegulatoryItem.opportunity_score.desc().nulls_last()
        if paging.sort == "-score"
        else RegulatoryItem.published_at.desc().nulls_last()
    )
    rows = list(
        db.scalars(
            q.order_by(order, RegulatoryItem.created_at.desc())
            .offset(paging.offset)
            .limit(paging.page_size)
        )
    )
    sector_service.attach(db, "regulatory_item", rows)
    return Page(
        items=[RegulatoryListOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/regulators", response_model=list[str])
def regulators(_: Reader, db: DB) -> list[str]:
    return list(
        db.scalars(
            select(RegulatoryItem.regulator)
            .where(RegulatoryItem.deleted_at.is_(None))
            .distinct()
            .order_by(RegulatoryItem.regulator)
        )
    )


@router.get("/calendar", response_model=list[CalendarEntry])
def calendar(
    _: Reader, db: DB, start: date | None = None, end: date | None = None
) -> list[CalendarEntry]:
    """RW-06: compliance deadlines; by default from 30 days ago to 180 days ahead."""
    start = start or date.today() - timedelta(days=30)
    end = end or date.today() + timedelta(days=180)
    return [CalendarEntry(**r) for r in regulatory_service.calendar(db, start, end)]


@router.post("", response_model=RegulatoryOut, status_code=201)
def create_item(body: RegulatoryCreate, user: Writer, db: DB) -> RegulatoryOut:
    text = body.text
    if body.file_id:
        from app.models.core import StoredFile

        stored = db.get(StoredFile, body.file_id)
        if stored is not None and stored.extracted_text:
            text = f"{text}\n\n{stored.extracted_text}".strip()
    hash_value = regulatory_service.dedupe_hash("manual", body.url, body.ref_no, body.title)
    if regulatory_service.find_by_hash(db, hash_value) is not None:
        raise Conflict("This notice was already added")
    item = regulatory_service.create_item(
        db,
        fields={
            "regulator": body.regulator,
            "title": body.title,
            "ref_no": body.ref_no,
            "url": body.url,
            "published_at": body.published_at,
        },
        raw_text=text,
        source=None,
        hash_value=hash_value,
        origin="manual",
    )
    item.file_id = body.file_id
    item.created_by = user.id
    if body.sectors:
        sector_service.set_sectors(db, "regulatory_item", item.id, body.sectors)
    db.commit()
    regulatory_service.enqueue_ai(item.id)
    return _detail(db, item)


@router.get("/{item_id}", response_model=RegulatoryOut)
def get_item(item_id: uuid.UUID, _: Reader, db: DB) -> RegulatoryOut:
    return _detail(db, regulatory_service.get_item(db, item_id))


@router.patch("/{item_id}", response_model=RegulatoryOut)
def update_item(item_id: uuid.UUID, body: RegulatoryUpdate, user: Writer, db: DB) -> RegulatoryOut:
    item = regulatory_service.get_item(db, item_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("deadlines") is not None:
        changes["deadlines"] = [
            {"date": d["date"].isoformat(), "description": d["description"]}
            for d in changes["deadlines"]
        ]
    return _detail(db, regulatory_service.update_item(db, item, changes, user))


@router.post("/{item_id}/link-accounts", response_model=RegulatoryOut)
def relink(item_id: uuid.UUID, _: Writer, db: DB) -> RegulatoryOut:
    """RW-04 again, e.g. after new accounts of an affected type were imported."""
    item = regulatory_service.get_item(db, item_id)
    regulatory_service.link_accounts(db, item)
    return _detail(db, item)


@router.post("/{item_id}/accounts", response_model=RegulatoryOut)
def add_account(item_id: uuid.UUID, body: LinkAccount, _: Writer, db: DB) -> RegulatoryOut:
    item = regulatory_service.get_item(db, item_id)
    regulatory_service.add_impact(db, item, account_service.get_account(db, body.account_id))
    return _detail(db, item)


@router.post("/{item_id}/create-tasks", response_model=RegulatoryOut)
def create_tasks(item_id: uuid.UUID, _: Writer, db: DB) -> RegulatoryOut:
    """RW-05 by hand: tasks for linked accounts that do not have one yet."""
    item = regulatory_service.get_item(db, item_id)
    regulatory_service.create_tasks(db, item)
    return _detail(db, item)


@router.post("/{item_id}/reprocess", response_model=RegulatoryOut, status_code=202)
def reprocess(item_id: uuid.UUID, _: Writer, db: DB) -> RegulatoryOut:
    item = regulatory_service.get_item(db, item_id)
    item.ai_status, item.ai_error = "pending", None
    db.commit()
    regulatory_service.enqueue_ai(item.id)
    return _detail(db, item)
