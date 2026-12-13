"""Contacts and interactions (AM-03, AM-04, AM-10). Read: Accounts R; write: Accounts W."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.errors import AppError
from app.core.permissions import Area, Level
from app.models.accounts import Contact
from app.models.core import User
from app.schemas.accounts import (
    ContactCreate,
    ContactOut,
    ContactUpdate,
    DuplicatePair,
    ImportReportOut,
    InteractionCreate,
    InteractionOut,
    MergeRequest,
)
from app.schemas.common import Page
from app.services import contact_service, import_service, merge_service

router = APIRouter(tags=["contacts"])

Reader = Annotated[User, Depends(require(Area.ACCOUNTS, Level.R))]
Writer = Annotated[User, Depends(require(Area.ACCOUNTS, Level.W))]
MAX_UPLOAD = 5 * 1024 * 1024


def _out(db: DB, contact: Contact) -> ContactOut:
    contact_service.account_names(db, [contact])
    return ContactOut.model_validate(contact)


@router.get("/contacts", response_model=Page[ContactOut])
def list_contacts(
    _: Reader,
    db: DB,
    paging: Paging,
    account_id: uuid.UUID | None = None,
    buying_role: str | None = None,
    consent_status: str | None = None,
) -> Page[ContactOut]:
    q = select(Contact).where(Contact.deleted_at.is_(None))
    if account_id:
        q = q.where(Contact.account_id == account_id)
    if buying_role:
        q = q.where(Contact.buying_role == buying_role)
    if consent_status:
        q = q.where(Contact.consent_status == consent_status)
    if paging.q:
        q = q.where(contact_service.search_filter(paging.q))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    order = Contact.name.asc() if paging.sort == "name" else Contact.created_at.desc()
    rows = list(db.scalars(q.order_by(order).offset(paging.offset).limit(paging.page_size)))
    contact_service.account_names(db, rows)
    return Page(
        items=[ContactOut.model_validate(c) for c in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/contacts", response_model=ContactOut, status_code=201)
def create_contact(body: ContactCreate, user: Writer, db: DB) -> ContactOut:
    return _out(db, contact_service.create_contact(db, body.model_dump(), user))


@router.post("/contacts/import", response_model=ImportReportOut)
async def import_contacts(user: Writer, db: DB, file: UploadFile = File(...)) -> ImportReportOut:
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise AppError("The file is larger than 5 MB", code="file_too_large", status_code=413)
    report = import_service.import_contacts(db, content, file.filename or "contacts.csv", user)
    return ImportReportOut(**report.as_dict())


@router.get("/contacts/duplicates", response_model=list[DuplicatePair])
def duplicates(_: Reader, db: DB) -> list[DuplicatePair]:
    return [DuplicatePair(**p) for p in import_service.contact_duplicates(db)]


@router.post("/contacts/merge", response_model=ContactOut)
def merge(body: MergeRequest, _: Writer, db: DB) -> ContactOut:
    return _out(db, merge_service.merge_contacts(db, body.target_id, body.source_ids))


@router.get("/contacts/{contact_id}", response_model=ContactOut)
def get_contact(contact_id: uuid.UUID, _: Reader, db: DB) -> ContactOut:
    return _out(db, contact_service.get_contact(db, contact_id))


@router.patch("/contacts/{contact_id}", response_model=ContactOut)
def update_contact(contact_id: uuid.UUID, body: ContactUpdate, _: Writer, db: DB) -> ContactOut:
    contact = contact_service.get_contact(db, contact_id)
    return _out(
        db, contact_service.update_contact(db, contact, body.model_dump(exclude_unset=True))
    )


@router.delete("/contacts/{contact_id}", status_code=204)
def delete_contact(contact_id: uuid.UUID, _: Writer, db: DB) -> None:
    contact_service.delete_contact(db, contact_service.get_contact(db, contact_id))


@router.post("/interactions", response_model=InteractionOut, status_code=201)
def log_interaction(body: InteractionCreate, user: Writer, db: DB) -> InteractionOut:
    item = contact_service.log_interaction(
        db,
        account_id=body.account_id,
        type_=body.type,
        occurred_at=body.occurred_at,
        subject=body.subject,
        body=body.body,
        direction=body.direction,
        contact_id=body.contact_id,
        user=user,
    )
    return InteractionOut.model_validate(item)
