"""Tender Radar API (TR-02..TR-13). Permissions per Section 4: Admin, Architect, BD Executive
and Bid Coordinator write; the Director approves (Go/No-Go decision); Marketing reads."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser, Paging, require
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Forbidden, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Account
from app.models.core import Source, StoredFile, User
from app.models.kb import KBItem
from app.models.tenders import (
    STAGES,
    Tender,
    TenderAward,
    TenderChecklistItem,
    TenderEvent,
    TenderFile,
)
from app.schemas.common import Page
from app.schemas.tenders import (
    AwardIn,
    AwardOut,
    BidPackOut,
    BoardColumn,
    ChecklistItemOut,
    ChecklistPatch,
    Decision,
    EventOut,
    ScoreCorrection,
    Stage,
    StageChange,
    TenderCreate,
    TenderFileOut,
    TenderListOut,
    TenderOut,
    TenderUpdate,
    TodayOut,
)
from app.services import bid_pack, file_service, sector_service, tender_service, text_extraction

router = APIRouter(prefix="/tenders", tags=["tenders"])

Reader = Annotated[User, Depends(require(Area.TENDERS, Level.R))]
Writer = Annotated[User, Depends(require(Area.TENDERS, Level.W))]
Approver = Annotated[User, Depends(require(Area.TENDERS, Level.A))]


def _writer_or_approver(user: CurrentUser) -> User:
    roles = user.roles
    if has_permission(roles, Area.TENDERS, Level.W) or has_permission(roles, Area.TENDERS, Level.A):
        return user
    raise Forbidden("Requires W or A on tenders")


WriterOrApprover = Annotated[User, Depends(_writer_or_approver)]

_SORTS = {
    "score": Tender.score,
    "closing_at": Tender.closing_at,
    "published_at": Tender.published_at,
    "created_at": Tender.created_at,
    "title": Tender.title,
    "agency_name": Tender.agency_name,
    "stage": Tender.stage,
}


def _detail(db: DB, tender: Tender) -> TenderOut:
    sector_service.attach(db, "tender", [tender])
    out = TenderOut.model_validate(tender)
    out.sector_tags = sector_service.get_sector_tags(db, "tender", tender.id)
    files = db.execute(
        select(TenderFile, StoredFile)
        .join(StoredFile, StoredFile.id == TenderFile.file_id)
        .where(TenderFile.tender_id == tender.id)
        .order_by(TenderFile.created_at)
    ).all()
    out.files = [
        TenderFileOut(
            id=link.id,
            file_id=stored.id,
            kind=link.kind,
            source_url=link.source_url,
            name=stored.original_name,
            mime_type=stored.mime_type,
            size=stored.size,
            ocr_used=stored.ocr_used,
            created_at=link.created_at,
        )
        for link, stored in files
    ]
    if tender.account_id and (account := db.get(Account, tender.account_id)):
        out.account_name = account.name
    if tender.source_id and (source := db.get(Source, tender.source_id)):
        out.source_name = source.name
    if tender.owner_id and (owner := db.get(User, tender.owner_id)):
        out.owner_name = owner.name
    award = db.scalar(select(TenderAward).where(TenderAward.tender_id == tender.id))
    out.award = AwardOut.model_validate(award) if award else None
    out.kb_titles = _kb_titles(db, tender)
    return out


def _kb_titles(db: DB, tender: Tender) -> dict[str, str]:
    """Titles of the knowledge-base items the score cites ("kb:<item>:<chunk>"), so the page
    names them instead of showing raw ids. Deleted items are left out."""
    ids: set[uuid.UUID] = set()
    for ref in (tender.score_details or {}).get("matched_capabilities") or []:
        parts = str(ref).split(":")
        if len(parts) >= 2:
            try:
                ids.add(uuid.UUID(parts[1]))
            except ValueError:
                continue
    if not ids:
        return {}
    rows = db.execute(
        select(KBItem.id, KBItem.title).where(KBItem.id.in_(ids), KBItem.deleted_at.is_(None))
    )
    return {str(item_id): title for item_id, title in rows}


@router.get("", response_model=Page[TenderListOut])
def list_tenders(
    user: Reader,
    db: DB,
    paging: Paging,
    stage: Annotated[list[Stage] | None, Query()] = None,
    sector: Annotated[str | None, Query(max_length=80)] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    it_only: bool = False,
    source_id: uuid.UUID | None = None,
    ai_status: str | None = None,
    mine: bool = False,
    open_only: bool = False,
    closing_before: datetime | None = None,
    closing_after: datetime | None = None,
) -> Page[TenderListOut]:
    q = select(Tender).where(Tender.deleted_at.is_(None))
    if stage:
        q = q.where(Tender.stage.in_(stage))
    if sector:
        q = q.where(sector_service.has_sector("tender", Tender.id, sector))
    if min_score is not None:
        q = q.where(Tender.score >= min_score)
    if it_only:
        q = q.where(Tender.is_it_related.is_(True))
    if source_id:
        q = q.where(Tender.source_id == source_id)
    if ai_status:
        q = q.where(Tender.ai_status == ai_status)
    if mine:
        q = q.where(Tender.owner_id == user.id)
    if open_only:
        q = q.where((Tender.closing_at.is_(None)) | (Tender.closing_at >= utcnow()))
    if closing_before:
        q = q.where(Tender.closing_at < closing_before)
    if closing_after:
        q = q.where(Tender.closing_at >= closing_after)
    if paging.q:
        q = q.where(tender_service.search_filter(paging.q))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    sort = paging.sort or "-created_at"
    col = _SORTS.get(sort.lstrip("-"), Tender.created_at)
    order = col.desc().nulls_last() if sort.startswith("-") else col.asc().nulls_last()
    rows = list(
        db.scalars(q.order_by(order, Tender.id).offset(paging.offset).limit(paging.page_size))
    )
    sector_service.attach(db, "tender", rows)
    return Page(
        items=[TenderListOut.model_validate(t) for t in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/today", response_model=TodayOut)
def today(user: Reader, db: DB) -> TodayOut:
    summary = tender_service.today_summary(db, user)
    sector_service.attach(db, "tender", summary["high_score"] + summary["deadlines_this_week"])
    return TodayOut.model_validate(summary, from_attributes=True)


@router.get("/board", response_model=list[BoardColumn])
def board(
    _: Reader,
    db: DB,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    per_stage: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[BoardColumn]:
    """TR-07 Kanban: tenders by stage, soonest closing first."""
    columns = []
    for stage in STAGES:
        q = select(Tender).where(Tender.deleted_at.is_(None), Tender.stage == stage)
        if min_score is not None:
            q = q.where(Tender.score >= min_score)
        total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
        rows = list(db.scalars(q.order_by(Tender.closing_at.asc().nulls_last()).limit(per_stage)))
        sector_service.attach(db, "tender", rows)
        columns.append(
            BoardColumn(
                stage=stage, total=total, items=[TenderListOut.model_validate(t) for t in rows]
            )
        )
    return columns


@router.post("", response_model=TenderOut, status_code=201)
def create_tender(body: TenderCreate, user: Writer, db: DB) -> TenderOut:
    data = body.model_dump(exclude_none=True)
    if body.url:
        data["url"] = str(body.url)
    return _detail(db, tender_service.create_manual(db, data, user))


@router.post("/upload", response_model=TenderOut, status_code=201)
def upload_tender(
    user: Writer,
    db: DB,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=3, max_length=1000)],
    agency_name: Annotated[str | None, Form(max_length=500)] = None,
    url: Annotated[str | None, Form(max_length=1000)] = None,
) -> TenderOut:
    """Add a tender from its advert PDF or image; the text is extracted (OCR if scanned)."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise AppError("File too large", code="file_too_large", status_code=413)
    stored = file_service.save_upload(db, data, file.filename or "tender.pdf")
    extracted = text_extraction.extract_text(data, stored.mime_type, max_pages=20)
    stored.extracted_text, stored.ocr_used = extracted.text, extracted.ocr_used
    fields = {"title": title, "agency_name": agency_name, "url": url, "raw_text": extracted.text}
    tender = tender_service.create_manual(db, {k: v for k, v in fields.items() if v}, user)
    tender_service.attach_file(db, tender, stored, "advert")
    db.commit()
    return _detail(db, tender)


@router.get("/{tender_id}", response_model=TenderOut)
def get_tender(tender_id: uuid.UUID, _: Reader, db: DB) -> TenderOut:
    return _detail(db, tender_service.get_tender(db, tender_id))


@router.patch("/{tender_id}", response_model=TenderOut)
def update_tender(tender_id: uuid.UUID, body: TenderUpdate, user: Writer, db: DB) -> TenderOut:
    tender = tender_service.get_tender(db, tender_id)
    changes = body.model_dump(exclude_unset=True)
    if "owner_id" in changes and changes["owner_id"] and not db.get(User, changes["owner_id"]):
        raise NotFound("Owner not found")
    return _detail(db, tender_service.update_fields(db, tender, changes, user))


@router.post("/{tender_id}/score", response_model=TenderOut)
def correct_score(tender_id: uuid.UUID, body: ScoreCorrection, user: Writer, db: DB) -> TenderOut:
    tender = tender_service.get_tender(db, tender_id)
    tender_service.correct_score(db, tender, body.score, body.reason, user)
    return _detail(db, tender)


@router.post("/{tender_id}/reprocess", response_model=TenderOut, status_code=202)
def reprocess(tender_id: uuid.UUID, _: Writer, db: DB) -> TenderOut:
    """Run the AI pipeline again (for example after adding a key or a document)."""
    tender = tender_service.get_tender(db, tender_id)
    tender.ai_status = "pending"
    db.commit()
    tender_service.enqueue_ai(tender.id)
    db.refresh(tender)
    return _detail(db, tender)


@router.post("/{tender_id}/stage", response_model=TenderOut)
def change_stage(tender_id: uuid.UUID, body: StageChange, user: Writer, db: DB) -> TenderOut:
    tender = tender_service.get_tender(db, tender_id)
    return _detail(db, tender_service.change_stage(db, tender, body.stage, body.reason, user))


@router.post("/{tender_id}/go-no-go", response_model=TenderOut)
def decide(tender_id: uuid.UUID, body: Decision, user: Approver, db: DB) -> TenderOut:
    """TR-08: the final Go/No-Go decision (Director, or Admin)."""
    tender = tender_service.get_tender(db, tender_id)
    return _detail(db, tender_service.decide(db, tender, body.decision, body.reason, user))


@router.post("/{tender_id}/go-no-go/assess", response_model=TenderOut, status_code=202)
def assess(tender_id: uuid.UUID, _: WriterOrApprover, db: DB) -> TenderOut:
    """TR-08: run the Go/No-Go assistant (eligibility vs company documents)."""
    tender = tender_service.get_tender(db, tender_id)
    tender_service.request_go_no_go(db, tender)
    db.refresh(tender)
    return _detail(db, tender)


@router.get("/{tender_id}/events", response_model=list[EventOut])
def events(tender_id: uuid.UUID, _: Reader, db: DB) -> list[EventOut]:
    tender_service.get_tender(db, tender_id)
    rows = db.scalars(
        select(TenderEvent)
        .where(TenderEvent.tender_id == tender_id)
        .order_by(TenderEvent.created_at.desc())
    )
    return [EventOut.model_validate(e) for e in rows]


@router.get("/{tender_id}/checklist", response_model=list[ChecklistItemOut])
def get_checklist(tender_id: uuid.UUID, _: Reader, db: DB) -> list[ChecklistItemOut]:
    tender = tender_service.get_tender(db, tender_id)
    return [ChecklistItemOut.model_validate(i) for i in tender_service.checklist(db, tender)]


@router.post("/{tender_id}/checklist/generate", response_model=list[ChecklistItemOut])
def generate_checklist(tender_id: uuid.UUID, _: Writer, db: DB) -> list[ChecklistItemOut]:
    """TR-09: build the compliance checklist from the required documents and match company
    documents from the knowledge base."""
    tender = tender_service.get_tender(db, tender_id)
    return [
        ChecklistItemOut.model_validate(i) for i in tender_service.generate_checklist(db, tender)
    ]


@router.patch("/{tender_id}/checklist", response_model=list[ChecklistItemOut])
def patch_checklist(
    tender_id: uuid.UUID, body: ChecklistPatch, _: Writer, db: DB
) -> list[ChecklistItemOut]:
    tender = tender_service.get_tender(db, tender_id)
    items = {i.id: i for i in tender_service.checklist(db, tender)}
    for item_id in body.delete:
        if item_id in items:
            db.delete(items.pop(item_id))
    for upd in body.update:
        row = items.get(upd.id)
        if row is None:
            raise NotFound(f"Checklist item {upd.id} not found")
        for key, value in upd.model_dump(exclude_unset=True, exclude={"id"}).items():
            setattr(row, key, value)
    position = max((i.position for i in items.values()), default=-1) + 1
    for n, new in enumerate(body.add):
        db.add(TenderChecklistItem(tender_id=tender.id, position=position + n, **new.model_dump()))
    db.commit()
    return [ChecklistItemOut.model_validate(i) for i in tender_service.checklist(db, tender)]


@router.post("/{tender_id}/bid-pack", response_model=BidPackOut, status_code=201)
def make_bid_pack(tender_id: uuid.UUID, user: Writer, db: DB) -> BidPackOut:
    """TR-09: export the bid pack as a DOCX and a ZIP (download via /files/{id})."""
    tender = tender_service.get_tender(db, tender_id)
    docx_file, zip_file = bid_pack.build_bid_pack(db, tender, user)
    return BidPackOut(docx_file_id=docx_file.id, zip_file_id=zip_file.id)


@router.post("/{tender_id}/award", response_model=AwardOut)
def record_award(tender_id: uuid.UUID, body: AwardIn, user: Writer, db: DB) -> AwardOut:
    """TR-12: record the published award result (winner, price, date)."""
    tender = tender_service.get_tender(db, tender_id)
    return AwardOut.model_validate(tender_service.record_award(db, tender, body.model_dump(), user))
