"""Signals inbox API (SG-05..SG-07).

The permission matrix (BRD Section 4) has no Signals row: signals follow Accounts (read R,
write W); "Add to Product Lane list" needs Product Lane W.
"""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.errors import Conflict
from app.core.permissions import Area, Level
from app.models.accounts import M9_SIGNAL_TYPES, Signal
from app.models.core import User
from app.schemas.common import Page
from app.schemas.signals import (
    ProductOption,
    SignalCreate,
    SignalDetailOut,
    SignalDismiss,
    SignalLink,
    SignalListOut,
    SignalToOpportunity,
    SignalToProductLane,
)
from app.services import account_service, sector_service, signal_service
from app.services.tender_service import PKT

router = APIRouter(prefix="/signals", tags=["signals"])

Reader = Annotated[User, Depends(require(Area.ACCOUNTS, Level.R))]
Writer = Annotated[User, Depends(require(Area.ACCOUNTS, Level.W))]
LaneWriter = Annotated[User, Depends(require(Area.PRODUCT_LANE, Level.W))]


def _detail(db: DB, signal: Signal) -> SignalDetailOut:
    signal_service.decorate(db, [signal])
    return SignalDetailOut.model_validate(signal)


@router.get("", response_model=Page[SignalListOut])
def list_signals(
    _: Reader,
    db: DB,
    paging: Paging,
    sector: str | None = None,
    signal_type: Annotated[str | None, Query(alias="type")] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    city: Annotated[str | None, Query(max_length=120)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: str = "new",
    include_filtered: bool = False,
) -> Page[SignalListOut]:
    """SG-06. `status`: new (default), actioned, dismissed or all. Items the AI judged not to
    be signals are hidden unless `include_filtered`. Dates are Pakistan days."""
    q = select(Signal).where(Signal.signal_type.in_(M9_SIGNAL_TYPES))
    if status != "all":
        q = q.where(Signal.status == status)
    if not include_filtered:
        q = q.where(Signal.ai_status != "filtered_out")
    if sector:
        q = q.where(sector_service.has_sector("signal", Signal.id, sector))
    if signal_type:
        q = q.where(Signal.signal_type == signal_type)
    if min_score is not None:
        q = q.where(Signal.opportunity_score >= min_score)
    if city:
        q = q.where(Signal.city.ilike(f"%{city.strip()}%"))
    seen_at = func.coalesce(Signal.published_at, Signal.created_at)
    if date_from:
        q = q.where(seen_at >= datetime.combine(date_from, time.min, PKT))
    if date_to:
        q = q.where(seen_at < datetime.combine(date_to + timedelta(days=1), time.min, PKT))
    if paging.q:
        q = q.where(signal_service.search_filter(paging.q))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    order = (
        Signal.opportunity_score.desc().nulls_last() if paging.sort == "-score" else seen_at.desc()
    )
    rows = list(
        db.scalars(
            q.order_by(order, Signal.created_at.desc())
            .offset(paging.offset)
            .limit(paging.page_size)
        )
    )
    signal_service.decorate(db, rows)
    return Page(
        items=[SignalListOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/products", response_model=list[ProductOption])
def products(_: Reader, db: DB) -> list[ProductOption]:
    return [ProductOption.model_validate(p) for p in signal_service.products(db)]


@router.post("", response_model=SignalDetailOut, status_code=201)
def create_signal(body: SignalCreate, user: Writer, db: DB) -> SignalDetailOut:
    account = account_service.get_account(db, body.account_id) if body.account_id else None
    hash_value = signal_service.dedupe_hash("manual", body.url, f"{body.title} {body.details}")
    if signal_service.find_by_hash(db, hash_value) is not None:
        raise Conflict("This signal was already added")
    signal = signal_service.create_signal(
        db,
        signal_type=body.signal_type,
        title=body.title,
        text=body.details or body.title,
        url=body.url,
        company=body.company_name or (account.name if account else None),
        city=body.city,
        user=user,
        account=account,
        sectors=body.sectors or None,
        hash_value=hash_value,
    )
    signal_service.enqueue_ai(signal.id)
    db.refresh(signal)
    return _detail(db, signal)


@router.get("/{signal_id}", response_model=SignalDetailOut)
def get_signal(signal_id: uuid.UUID, _: Reader, db: DB) -> SignalDetailOut:
    return _detail(db, signal_service.get_signal(db, signal_id))


@router.patch("/{signal_id}/account", response_model=SignalDetailOut)
def link_account(signal_id: uuid.UUID, body: SignalLink, _: Writer, db: DB) -> SignalDetailOut:
    signal = signal_service.get_signal(db, signal_id)
    signal_service.link_account(db, signal, body.account_id, body.company_name)
    return _detail(db, signal)


@router.post("/{signal_id}/opportunity", response_model=SignalDetailOut, status_code=201)
def to_opportunity(
    signal_id: uuid.UUID, body: SignalToOpportunity, user: Writer, db: DB
) -> SignalDetailOut:
    signal = signal_service.get_signal(db, signal_id)
    signal_service.create_opportunity(db, signal, body.model_dump(), user)
    return _detail(db, signal)


@router.post("/{signal_id}/product-lead", response_model=SignalDetailOut, status_code=201)
def to_product_lane(
    signal_id: uuid.UUID, body: SignalToProductLane, user: LaneWriter, db: DB
) -> SignalDetailOut:
    signal = signal_service.get_signal(db, signal_id)
    signal_service.add_to_product_lane(db, signal, body.product_kb_id, user)
    return _detail(db, signal)


@router.post("/{signal_id}/dismiss", response_model=SignalDetailOut)
def dismiss(signal_id: uuid.UUID, body: SignalDismiss, user: Writer, db: DB) -> SignalDetailOut:
    signal = signal_service.get_signal(db, signal_id)
    signal_service.dismiss(db, signal, body.reason, user)
    return _detail(db, signal)


@router.post("/{signal_id}/reopen", response_model=SignalDetailOut)
def reopen(signal_id: uuid.UUID, _: Writer, db: DB) -> SignalDetailOut:
    signal = signal_service.get_signal(db, signal_id)
    if signal.status != "dismissed":
        raise Conflict("Only dismissed signals can be reopened")
    signal_service.reopen(db, signal)
    return _detail(db, signal)


@router.post("/{signal_id}/rescore", response_model=SignalDetailOut, status_code=202)
def rescore(signal_id: uuid.UUID, _: Writer, db: DB) -> SignalDetailOut:
    signal = signal_service.get_signal(db, signal_id)
    signal.ai_status, signal.ai_error = "pending", None
    db.commit()
    signal_service.enqueue_ai(signal.id)
    db.refresh(signal)
    return _detail(db, signal)
