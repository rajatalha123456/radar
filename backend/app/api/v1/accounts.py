"""Account Map: accounts, import, duplicates and merge, timeline, warmth and next best action
(AM-01, AM-02, AM-04, AM-07, AM-08, AM-10, TR-13). Read: Accounts R; write: Accounts W."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.errors import AppError
from app.core.permissions import Area, Level
from app.models.accounts import Account, Opportunity, Signal
from app.models.core import User
from app.models.sectors import AccountType
from app.models.tenders import Tender
from app.schemas.accounts import (
    AccountCreate,
    AccountDetailOut,
    AccountOut,
    AccountUpdate,
    ContactOut,
    DuplicatePair,
    ImportReportOut,
    MergeRequest,
    NextBestAction,
    OpportunityOut,
    SignalOut,
    TaskOut,
    TimelineItem,
    WarmthOut,
)
from app.schemas.common import Page
from app.schemas.tenders import TenderListOut
from app.services import (
    account_ai,
    account_service,
    contact_service,
    import_service,
    merge_service,
    pipeline_service,
    sector_service,
    warmth_service,
    website_service,
)

router = APIRouter(prefix="/accounts", tags=["accounts"])

Reader = Annotated[User, Depends(require(Area.ACCOUNTS, Level.R))]
Writer = Annotated[User, Depends(require(Area.ACCOUNTS, Level.W))]
MAX_UPLOAD = 5 * 1024 * 1024


def _out(db: DB, account: Account) -> AccountOut:
    account_service.decorate(db, [account])
    return AccountOut.model_validate(account)


@router.get("", response_model=Page[AccountOut])
def list_accounts(
    _: Reader,
    db: DB,
    paging: Paging,
    type: str | None = None,
    sector: str | None = None,
    owner_id: uuid.UUID | None = None,
    status: str | None = None,
    tier: str | None = None,
) -> Page[AccountOut]:
    q = select(Account).where(Account.deleted_at.is_(None))
    if type:
        q = q.join(AccountType, AccountType.id == Account.account_type_id).where(
            AccountType.slug == type
        )
    if sector:
        q = q.where(sector_service.has_sector("account", Account.id, sector))
    if owner_id:
        q = q.where(Account.owner_id == owner_id)
    if status:
        q = q.where(Account.status == status)
    if tier:
        q = q.where(Account.tier == tier)
    if paging.q:
        q = q.where(account_service.search_filter(paging.q))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    orders: dict[str, Any] = {
        "name": Account.name.asc(),
        "warmth": Account.warmth_score.desc().nulls_last(),
        "-created_at": Account.created_at.desc(),
    }
    order = orders.get(paging.sort or "", Account.created_at.desc())
    rows = list(db.scalars(q.order_by(order).offset(paging.offset).limit(paging.page_size)))
    account_service.decorate(db, rows)
    return Page(
        items=[AccountOut.model_validate(a) for a in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("", response_model=AccountOut, status_code=201)
def create_account(body: AccountCreate, user: Writer, db: DB) -> AccountOut:
    return _out(db, account_service.create_account(db, body.model_dump(), user))


@router.post("/import", response_model=ImportReportOut)
async def import_accounts(user: Writer, db: DB, file: UploadFile = File(...)) -> ImportReportOut:
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise AppError("The file is larger than 5 MB", code="file_too_large", status_code=413)
    report = import_service.import_accounts(db, content, file.filename or "accounts.csv", user)
    return ImportReportOut(**report.as_dict())


@router.get("/duplicates", response_model=list[DuplicatePair])
def duplicates(_: Reader, db: DB) -> list[DuplicatePair]:
    return [DuplicatePair(**p) for p in import_service.account_duplicates(db)]


@router.post("/merge", response_model=AccountOut)
def merge(body: MergeRequest, _: Writer, db: DB) -> AccountOut:
    target = merge_service.merge_accounts(db, body.target_id, body.source_ids)
    return _out(db, target)


@router.get("/{account_id}", response_model=AccountDetailOut)
def get_account(account_id: uuid.UUID, _: Reader, db: DB) -> AccountDetailOut:
    account = account_service.get_account(db, account_id)
    account_service.decorate(db, [account])
    signals = db.scalars(
        select(Signal)
        .where(Signal.account_id == account.id, Signal.ai_status != "filtered_out")
        .order_by(Signal.created_at.desc())
        .limit(50)
    )
    tenders = list(
        db.scalars(
            select(Tender)
            .where(Tender.account_id == account.id, Tender.deleted_at.is_(None))
            .order_by(Tender.created_at.desc())
            .limit(50)
        )
    )
    sector_service.attach(db, "tender", tenders)
    nba = account_ai.stored(account)
    return AccountDetailOut.model_validate(
        {
            **AccountOut.model_validate(account).model_dump(),
            "notes": account.notes,
            "parent_account_id": account.parent_account_id,
            "next_best_action": NextBestAction(**nba) if nba and nba.get("action") else None,
            "next_best_action_at": account.next_best_action_at,
            "next_best_action_problem": account_ai.last_problem(db, account),
            "signals": [SignalOut.model_validate(s) for s in signals],
            "website_check": account.website_check,
            "website_checked_at": account.website_checked_at,
            "tenders": [TenderListOut.model_validate(t) for t in tenders],
        }
    )


@router.post("/{account_id}/website-check", response_model=AccountDetailOut)
def run_website_check(account_id: uuid.UUID, user: Writer, db: DB) -> AccountDetailOut:
    """SG-03 on demand: one request to the account's public home page."""
    account = account_service.get_account(db, account_id)
    website_service.check_account(db, account)
    return get_account(account_id, user, db)


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(account_id: uuid.UUID, body: AccountUpdate, _: Writer, db: DB) -> AccountOut:
    account = account_service.get_account(db, account_id)
    changes = body.model_dump(exclude_unset=True)
    return _out(db, account_service.update_account(db, account, changes))


@router.delete("/{account_id}", status_code=204)
def delete_account(account_id: uuid.UUID, _: Writer, db: DB) -> None:
    account_service.delete_account(db, account_service.get_account(db, account_id))


@router.get("/{account_id}/timeline", response_model=list[TimelineItem])
def timeline(
    account_id: uuid.UUID,
    _: Reader,
    db: DB,
    contact_id: uuid.UUID | None = None,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[TimelineItem]:
    account = account_service.get_account(db, account_id)
    rows = account_service.timeline(db, account, contact_id=contact_id, limit=limit, before=before)
    return [TimelineItem(**r) for r in rows]


@router.get("/{account_id}/contacts", response_model=list[ContactOut])
def account_contacts(account_id: uuid.UUID, _: Reader, db: DB) -> list[ContactOut]:
    from app.models.accounts import Contact

    account = account_service.get_account(db, account_id)
    rows = list(
        db.scalars(
            select(Contact)
            .where(Contact.account_id == account.id, Contact.deleted_at.is_(None))
            .order_by(Contact.name)
        )
    )
    contact_service.account_names(db, rows)
    return [ContactOut.model_validate(c) for c in rows]


@router.get("/{account_id}/opportunities", response_model=list[OpportunityOut])
def account_opportunities(account_id: uuid.UUID, _: Reader, db: DB) -> list[OpportunityOut]:
    account = account_service.get_account(db, account_id)
    rows = list(
        db.scalars(
            select(Opportunity)
            .where(Opportunity.account_id == account.id, Opportunity.deleted_at.is_(None))
            .order_by(Opportunity.created_at.desc())
        )
    )
    pipeline_service.decorate_opportunities(db, rows)
    return [OpportunityOut.model_validate(o) for o in rows]


@router.get("/{account_id}/tasks", response_model=list[TaskOut])
def account_tasks(account_id: uuid.UUID, _: Reader, db: DB) -> list[TaskOut]:
    account = account_service.get_account(db, account_id)
    tasks = pipeline_service.linked_labels(db, account_service.open_tasks(db, account))
    return [TaskOut.model_validate(t) for t in tasks]


@router.get("/{account_id}/warmth", response_model=WarmthOut)
def warmth(account_id: uuid.UUID, _: Reader, db: DB) -> WarmthOut:
    account = account_service.get_account(db, account_id)
    parts = warmth_service.breakdown(db, account)
    return WarmthOut(score=sum(parts.values()), components=parts)


@router.post("/{account_id}/next-best-action", status_code=202)
def next_best_action(account_id: uuid.UUID, _: Writer, db: DB) -> dict[str, str]:
    """AM-08: queue a fresh suggestion; the account page polls until it changes."""
    account = account_service.get_account(db, account_id)
    if account.confidential:
        raise AppError(
            "AI is off for confidential accounts unless a no-training provider is set up "
            "(Section 7).",
            code="ai_confidential",
            status_code=409,
        )
    account_ai.enqueue(account.id)
    return {"status": "queued"}
