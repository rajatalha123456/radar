"""Product Lane API (PL-01..PL-07): products and ICPs, lead lists, sequences with approval,
enrolment, messages and replies, and the suppression list.

Permission matrix row "Product Lane outreach": Admin W, Director A, Architect none,
BD Executive W, Bid Coordinator none, Marketing W. A Director approves sequences (A) and may
pause them or stop an enrolment, but does not edit them.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy import func, or_, select

from app.api.deps import DB, Paging, require
from app.core.config import get_settings
from app.core.errors import AppError, Forbidden, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Account, ProductLead
from app.models.core import User
from app.models.outreach import Enrollment, OutreachMessage, Sequence, Suppression
from app.schemas.accounts import ContactOut, ImportReportOut
from app.schemas.common import Page
from app.schemas.outreach import (
    DemoUpdate,
    EnrollIn,
    EnrollmentOut,
    EnrollOut,
    Icp,
    LeadContactIn,
    LeadCreate,
    LeadOut,
    LeadUpdate,
    MessageOut,
    MessageUpdate,
    OutreachMailbox,
    OutreachStatus,
    PreviewStep,
    ProductOut,
    ReplyIn,
    SequenceCreate,
    SequenceOut,
    SequenceUpdate,
    SuppressionIn,
    SuppressionOut,
)
from app.services import (
    lead_enrichment,
    outreach_replies,
    outreach_sender,
    outreach_service,
    product_service,
    settings_service,
)

router = APIRouter(tags=["product-lane"])

Reader = Annotated[User, Depends(require(Area.PRODUCT_LANE, Level.R))]
Writer = Annotated[User, Depends(require(Area.PRODUCT_LANE, Level.W))]
Approver = Annotated[User, Depends(require(Area.PRODUCT_LANE, Level.A))]

MAX_UPLOAD = 5 * 1024 * 1024


def _writer_or_approver(user: User) -> None:
    roles = user.roles
    if not (
        has_permission(roles, Area.PRODUCT_LANE, Level.W)
        or has_permission(roles, Area.PRODUCT_LANE, Level.A)
    ):
        raise Forbidden("You cannot change Product Lane")


# ------------------------------------------------------------------ products (PL-01)
@router.get("/products", response_model=list[ProductOut])
def list_products(_: Reader, db: DB) -> list[ProductOut]:
    return [ProductOut(**p) for p in product_service.catalogue(db)]


@router.put("/products/{product_id}/icp", response_model=ProductOut)
def set_icp(product_id: uuid.UUID, body: Icp, _: Writer, db: DB) -> ProductOut:
    item = product_service.get_product(db, product_id)
    product_service.set_icp(db, item, body.model_dump())
    return next(ProductOut(**p) for p in product_service.catalogue(db) if p["id"] == item.id)


# ------------------------------------------------------------------ leads (PL-02, PL-03, PL-07)
def _lead_out(db: DB, lead: ProductLead) -> LeadOut:
    return LeadOut(**product_service.lead_rows(db, [lead])[0])


@router.get("/product-leads", response_model=Page[LeadOut])
def list_leads(
    _: Reader,
    db: DB,
    paging: Paging,
    product_kb_id: uuid.UUID | None = None,
    status: str | None = None,
    demo_status: str | None = None,
    source: str | None = None,
) -> Page[LeadOut]:
    q = select(ProductLead).join(Account, Account.id == ProductLead.account_id)
    if product_kb_id:
        q = q.where(ProductLead.product_kb_id == product_kb_id)
    if status:
        q = q.where(ProductLead.status == status)
    if demo_status:
        q = q.where(ProductLead.demo_status == demo_status)
    if source:
        q = q.where(ProductLead.source == source)
    if paging.q:
        q = q.where(Account.name.ilike(f"%{paging.q}%"))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(
        db.scalars(
            q.order_by(ProductLead.fit_score.desc().nulls_last(), Account.name)
            .offset(paging.offset)
            .limit(paging.page_size)
        )
    )
    return Page(
        items=[LeadOut(**r) for r in product_service.lead_rows(db, rows)],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/product-leads", response_model=LeadOut, status_code=201)
def create_lead(body: LeadCreate, user: Writer, db: DB) -> LeadOut:
    return _lead_out(db, product_service.create_lead(db, body.model_dump(), user))


@router.post("/product-leads/import", response_model=ImportReportOut)
async def import_leads(
    user: Writer,
    db: DB,
    product_kb_id: Annotated[uuid.UUID, Query()],
    file: UploadFile = File(...),
) -> ImportReportOut:
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise AppError("The file is larger than 5 MB", code="file_too_large", status_code=413)
    product = product_service.get_product(db, product_kb_id)
    report = product_service.import_leads(db, product, content, file.filename or "leads.csv", user)
    return ImportReportOut(**report.as_dict())


@router.patch("/product-leads/{lead_id}", response_model=LeadOut)
def update_lead(lead_id: uuid.UUID, body: LeadUpdate, _: Writer, db: DB) -> LeadOut:
    lead = product_service.get_lead(db, lead_id)
    return _lead_out(db, product_service.update_lead(db, lead, body.model_dump(exclude_unset=True)))


@router.delete("/product-leads/{lead_id}", status_code=204)
def delete_lead(lead_id: uuid.UUID, _: Writer, db: DB) -> None:
    lead = product_service.get_lead(db, lead_id)
    if db.scalar(
        select(Enrollment.id).where(
            Enrollment.product_lead_id == lead.id, Enrollment.status == "active"
        )
    ):
        raise AppError("Stop the lead's active sequence first", code="in_sequence")
    db.delete(lead)
    db.commit()


@router.post("/product-leads/{lead_id}/enrich", response_model=LeadOut)
def enrich_lead(lead_id: uuid.UUID, user: Writer, db: DB) -> LeadOut:
    lead = product_service.get_lead(db, lead_id)
    return _lead_out(db, lead_enrichment.enrich(db, lead, user))


@router.post("/product-leads/{lead_id}/contacts", response_model=ContactOut, status_code=201)
def add_lead_contact(lead_id: uuid.UUID, body: LeadContactIn, user: Writer, db: DB) -> ContactOut:
    lead = product_service.get_lead(db, lead_id)
    contact = lead_enrichment.add_contact_from_site(db, lead, body.email, body.name, user)
    return ContactOut.model_validate(contact)


@router.post("/product-leads/{lead_id}/demo", response_model=LeadOut)
def set_demo(lead_id: uuid.UUID, body: DemoUpdate, user: Writer, db: DB) -> LeadOut:
    lead = product_service.get_lead(db, lead_id)
    return _lead_out(db, product_service.set_demo(db, lead, body.status, user, body.note))


# ------------------------------------------------------------------ sequences (PL-04)
def _seq_out(db: DB, seq: Sequence) -> SequenceOut:
    return SequenceOut(**outreach_service.sequence_rows(db, [seq])[0])


@router.get("/outreach/status", response_model=OutreachStatus)
def outreach_status(_: Reader, db: DB) -> OutreachStatus:
    w = outreach_service.window(db)
    cfg = settings_service.get(db, "outreach")
    from app.core.db import utcnow

    now = utcnow()
    boxes = [
        OutreachMailbox(
            id=b.id,
            email=b.email,
            daily_limit=b.daily_limit,
            sent_today=outreach_sender.sent_today(db, b, now, w),
            has_imap=bool(b.imap_host),
        )
        for b in outreach_service.outreach_mailboxes(db)
    ]
    return OutreachStatus(
        sending_enabled=get_settings().outreach_sending_enabled,
        window={
            "start": cfg.get("window_start"),
            "end": cfg.get("window_end"),
            "working_days": cfg.get("working_days"),
            "open_now": w.is_open(now),
            "next_open": w.next_open(now),
        },
        mailboxes=boxes,
    )


@router.get("/sequences", response_model=list[SequenceOut])
def list_sequences(
    _: Reader, db: DB, status: str | None = None, product_kb_id: uuid.UUID | None = None
) -> list[SequenceOut]:
    q = select(Sequence)
    if status:
        q = q.where(Sequence.status == status)
    if product_kb_id:
        q = q.where(Sequence.product_kb_id == product_kb_id)
    rows = list(db.scalars(q.order_by(Sequence.created_at.desc()).limit(200)))
    return [SequenceOut(**r) for r in outreach_service.sequence_rows(db, rows)]


@router.post("/sequences", response_model=SequenceOut, status_code=201)
def create_sequence(body: SequenceCreate, user: Writer, db: DB) -> SequenceOut:
    seq = outreach_service.create_sequence(db, body.model_dump(), user)
    return _seq_out(db, seq)


@router.get("/sequences/{sequence_id}", response_model=SequenceOut)
def get_sequence(sequence_id: uuid.UUID, _: Reader, db: DB) -> SequenceOut:
    return _seq_out(db, outreach_service.get_sequence(db, sequence_id))


@router.patch("/sequences/{sequence_id}", response_model=SequenceOut)
def update_sequence(
    sequence_id: uuid.UUID, body: SequenceUpdate, user: Writer, db: DB
) -> SequenceOut:
    seq = outreach_service.get_sequence(db, sequence_id)
    changes = body.model_dump(exclude_unset=True)
    if "steps" in changes and changes["steps"] is None:
        changes.pop("steps")
    return _seq_out(db, outreach_service.update_sequence(db, seq, changes, user))


@router.post("/sequences/{sequence_id}/submit", response_model=SequenceOut)
def submit_sequence(sequence_id: uuid.UUID, user: Writer, db: DB) -> SequenceOut:
    seq = outreach_service.get_sequence(db, sequence_id)
    return _seq_out(db, outreach_service.submit(db, seq, user))


@router.post("/sequences/{sequence_id}/approve", response_model=SequenceOut)
def approve_sequence(sequence_id: uuid.UUID, user: Approver, db: DB) -> SequenceOut:
    seq = outreach_service.get_sequence(db, sequence_id)
    return _seq_out(db, outreach_service.approve(db, seq, user))


@router.post("/sequences/{sequence_id}/pause", response_model=SequenceOut)
def pause_sequence(sequence_id: uuid.UUID, user: Reader, db: DB) -> SequenceOut:
    _writer_or_approver(user)
    seq = outreach_service.get_sequence(db, sequence_id)
    return _seq_out(db, outreach_service.pause(db, seq, user))


@router.get("/sequences/{sequence_id}/preview", response_model=list[PreviewStep])
def preview_sequence(
    sequence_id: uuid.UUID, _: Reader, db: DB, contact_id: uuid.UUID | None = None
) -> list[PreviewStep]:
    seq = outreach_service.get_sequence(db, sequence_id)
    return [PreviewStep(**p) for p in outreach_service.preview(db, seq, contact_id)]


@router.post("/sequences/{sequence_id}/enroll", response_model=EnrollOut)
def enroll(sequence_id: uuid.UUID, body: EnrollIn, user: Writer, db: DB) -> EnrollOut:
    seq = outreach_service.get_sequence(db, sequence_id)
    result = outreach_service.enroll(
        db,
        seq,
        user,
        mailbox_id=body.mailbox_id,
        lead_ids=body.lead_ids,
        contact_ids=body.contact_ids,
    )
    return EnrollOut(enrolled=result["enrolled"], skipped=result["skipped"])


@router.get("/sequences/{sequence_id}/enrollments", response_model=list[EnrollmentOut])
def list_enrollments(
    sequence_id: uuid.UUID, _: Reader, db: DB, status: str | None = None
) -> list[EnrollmentOut]:
    q = select(Enrollment).where(Enrollment.sequence_id == sequence_id)
    if status:
        q = q.where(Enrollment.status == status)
    rows = list(db.scalars(q.order_by(Enrollment.created_at.desc()).limit(500)))
    return [EnrollmentOut(**r) for r in outreach_service.enrollment_rows(db, rows)]


def _enrollment(db: DB, enrollment_id: uuid.UUID) -> Enrollment:
    enr = db.get(Enrollment, enrollment_id)
    if enr is None:
        raise NotFound("Enrolment not found")
    return enr


@router.post("/enrollments/{enrollment_id}/stop", response_model=EnrollmentOut)
def stop_enrollment(enrollment_id: uuid.UUID, user: Reader, db: DB) -> EnrollmentOut:
    _writer_or_approver(user)
    enr = outreach_service.stop_enrollment(db, _enrollment(db, enrollment_id), user)
    return EnrollmentOut(**outreach_service.enrollment_rows(db, [enr])[0])


@router.post("/enrollments/{enrollment_id}/reply", response_model=MessageOut, status_code=201)
def record_reply(enrollment_id: uuid.UUID, body: ReplyIn, user: Writer, db: DB) -> MessageOut:
    """A reply that reached someone another way, pasted in: same effects as an IMAP reply."""
    enr = _enrollment(db, enrollment_id)
    row = outreach_replies.record_reply(
        db, enr, from_email=None, subject=body.subject, body=body.body, user=user
    )
    db.refresh(row)
    return MessageOut(**outreach_replies.message_rows(db, [row])[0])


# ------------------------------------------------------------------ messages (PL-05)
@router.get("/messages", response_model=Page[MessageOut])
def list_messages(
    _: Reader,
    db: DB,
    paging: Paging,
    direction: str | None = None,
    category: str | None = None,
    status: str | None = None,
    sequence_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
) -> Page[MessageOut]:
    q = select(OutreachMessage)
    if direction:
        q = q.where(OutreachMessage.direction == direction)
    if category == "uncategorised":
        q = q.where(OutreachMessage.reply_category.is_(None), OutreachMessage.is_bounce.is_(False))
    elif category:
        q = q.where(OutreachMessage.reply_category == category)
    if status:
        q = q.where(OutreachMessage.status == status)
    if contact_id:
        q = q.where(OutreachMessage.contact_id == contact_id)
    if sequence_id:
        q = q.where(
            OutreachMessage.enrollment_id.in_(
                select(Enrollment.id).where(Enrollment.sequence_id == sequence_id)
            )
        )
    if paging.q:
        like = f"%{paging.q}%"
        q = q.where(
            or_(
                OutreachMessage.subject.ilike(like),
                OutreachMessage.to_email.ilike(like),
                OutreachMessage.from_email.ilike(like),
            )
        )
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(
        db.scalars(
            q.order_by(OutreachMessage.created_at.desc())
            .offset(paging.offset)
            .limit(paging.page_size)
        )
    )
    return Page(
        items=[MessageOut(**r) for r in outreach_replies.message_rows(db, rows)],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.patch("/messages/{message_id}", response_model=MessageOut)
def categorise(message_id: uuid.UUID, body: MessageUpdate, user: Writer, db: DB) -> MessageOut:
    row = db.get(OutreachMessage, message_id)
    if row is None:
        raise NotFound("Message not found")
    outreach_replies.apply_category(db, row, body.reply_category, by="user", user=user)
    return MessageOut(**outreach_replies.message_rows(db, [row])[0])


# ------------------------------------------------------------------ suppression (PL-06)
@router.get("/suppression", response_model=Page[SuppressionOut])
def list_suppression(_: Reader, db: DB, paging: Paging) -> Page[SuppressionOut]:
    q = select(Suppression)
    if paging.q:
        like = f"%{paging.q.lower()}%"
        q = q.where(or_(Suppression.email.ilike(like), Suppression.domain.ilike(like)))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(
        q.order_by(Suppression.added_at.desc()).offset(paging.offset).limit(paging.page_size)
    )
    return Page(
        items=[SuppressionOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/suppression", response_model=SuppressionOut, status_code=201)
def add_suppression(body: SuppressionIn, _: Writer, db: DB) -> SuppressionOut:
    row = outreach_service.suppress(
        db, email=body.email, domain=body.domain, reason=body.reason, note=body.note
    )
    return SuppressionOut.model_validate(row)


@router.delete("/suppression/{suppression_id}", status_code=204)
def remove_suppression(suppression_id: uuid.UUID, _: Writer, db: DB) -> None:
    row = db.get(Suppression, suppression_id)
    if row is None:
        raise NotFound("Entry not found")
    outreach_service.remove_suppression(db, row)
