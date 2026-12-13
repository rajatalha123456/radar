"""Merge duplicate accounts and contacts (AM-10).

Everything that points at a merged record moves to the record kept; the merged record is soft
deleted and remembers where it went (`merged_into_id`), so later tenders from the same agency
find the survivor (account_service.find_or_create).
"""

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError
from app.models.accounts import Account, Contact, Interaction, Opportunity, Signal, Task
from app.models.regulatory import RegulatoryImpact
from app.models.tenders import Tender
from app.services import account_service, contact_service, sector_service

FILL_FIELDS_ACCOUNT = (
    "regulator",
    "city",
    "website",
    "tier",
    "owner_id",
    "notes",
    "parent_account_id",
)
FILL_FIELDS_CONTACT = (
    "account_id",
    "designation",
    "buying_role",
    "email",
    "phone",
    "notes",
    "owner_id",
)


def merge_accounts(db: Session, target_id: uuid.UUID, source_ids: list[uuid.UUID]) -> Account:
    target = account_service.get_account(db, target_id)
    sources = [account_service.get_account(db, i) for i in dict.fromkeys(source_ids)]
    if any(s.id == target.id for s in sources):
        raise AppError("An account cannot be merged into itself", code="validation_error")
    if not sources:
        raise AppError("Choose at least one account to merge", code="validation_error")
    for src in sources:
        for col in FILL_FIELDS_ACCOUNT:
            if getattr(target, col) in (None, "") and getattr(src, col) not in (None, ""):
                setattr(target, col, getattr(src, col))
        target.confidential = target.confidential or src.confidential
        target.tags = sorted(set(target.tags or []) | set(src.tags or []))
        for model in (Contact, Interaction, Opportunity, Signal, Tender):
            db.execute(update(model).where(model.account_id == src.id).values(account_id=target.id))
        db.execute(
            update(Account)
            .where(Account.parent_account_id == src.id)
            .values(parent_account_id=target.id)
        )
        db.execute(
            update(Task)
            .where(Task.entity_type == "account", Task.entity_id == src.id)
            .values(entity_id=target.id)
        )
        _move_impacts(db, src.id, target.id)
        _dedupe_signals(db, target.id)
        sector_service.move_tags(db, "account", src.id, target.id)
        src.merged_into_id = target.id
        src.deleted_at = utcnow()
        # Free the unique name so a new account with this exact name maps to the survivor.
        src.normalized_name = f"{src.normalized_name[:250]}#merged-{src.id.hex[:12]}"
    if target.parent_account_id == target.id:
        target.parent_account_id = None
    db.commit()
    return target


def _move_impacts(db: Session, from_id: uuid.UUID, to_id: uuid.UUID) -> None:
    have = set(
        db.scalars(
            select(RegulatoryImpact.regulatory_item_id).where(RegulatoryImpact.account_id == to_id)
        )
    )
    for impact in db.scalars(
        select(RegulatoryImpact).where(RegulatoryImpact.account_id == from_id)
    ):
        if impact.regulatory_item_id in have:
            db.delete(impact)
        else:
            impact.account_id = to_id
    db.flush()


def _dedupe_signals(db: Session, account_id: uuid.UUID) -> None:
    """One signal per referenced record per account (account_service.add_signal)."""
    seen: set[tuple[str | None, uuid.UUID | None]] = set()
    for s in db.scalars(
        select(Signal).where(Signal.account_id == account_id).order_by(Signal.created_at)
    ):
        key = (s.ref_type, s.ref_id)
        if s.ref_id is not None and key in seen:
            db.delete(s)
        seen.add(key)
    db.flush()


def merge_contacts(db: Session, target_id: uuid.UUID, source_ids: list[uuid.UUID]) -> Contact:
    target = contact_service.get_contact(db, target_id)
    sources = [contact_service.get_contact(db, i) for i in dict.fromkeys(source_ids)]
    if any(s.id == target.id for s in sources):
        raise AppError("A contact cannot be merged into itself", code="validation_error")
    if not sources:
        raise AppError("Choose at least one contact to merge", code="validation_error")
    for src in sources:
        email = src.email
        for col in FILL_FIELDS_CONTACT:
            if getattr(target, col) in (None, "") and getattr(src, col) not in (None, ""):
                setattr(target, col, getattr(src, col))
        if target.email == email and src.email == email:
            src.email = None  # one live contact per e-mail
        target.do_not_contact = target.do_not_contact or src.do_not_contact
        if src.consent_status == "opted_out":
            target.consent_status = "opted_out"
        if src.data_source and src.data_source not in target.data_source:
            target.data_source = f"{target.data_source}; {src.data_source}"[:200]
        db.execute(
            update(Interaction).where(Interaction.contact_id == src.id).values(contact_id=target.id)
        )
        db.execute(
            update(Opportunity)
            .where(Opportunity.primary_contact_id == src.id)
            .values(primary_contact_id=target.id)
        )
        db.execute(
            update(Task)
            .where(Task.entity_type == "contact", Task.entity_id == src.id)
            .values(entity_id=target.id)
        )
        src.merged_into_id = target.id
        src.deleted_at = utcnow()
    db.commit()
    return target
