"""Contacts (AM-03) and logged interactions (AM-04).

Only business contact data is stored, and every contact keeps where its data came from
(NFR-04). Do-not-contact is honoured by every later outbound feature.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.models.accounts import (
    BUYING_ROLES,
    CONSENT_STATUSES,
    INTERACTION_TYPES,
    Account,
    Contact,
    Interaction,
)
from app.models.core import User

CONTACT_FIELDS = (
    "account_id",
    "name",
    "designation",
    "buying_role",
    "email",
    "phone",
    "data_source",
    "consent_status",
    "do_not_contact",
    "notes",
    "owner_id",
    "tags",
)


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    return email.strip().lower() or None


def get_contact(db: Session, contact_id: uuid.UUID) -> Contact:
    contact = db.get(Contact, contact_id)
    if contact is None or contact.deleted_at is not None:
        raise NotFound("Contact not found")
    return contact


def _validate(db: Session, data: dict[str, Any]) -> None:
    if data.get("buying_role") and data["buying_role"] not in BUYING_ROLES:
        raise AppError(f"Unknown buying role '{data['buying_role']}'", code="validation_error")
    if data.get("consent_status") and data["consent_status"] not in CONSENT_STATUSES:
        raise AppError("Unknown consent status", code="validation_error")
    if data.get("account_id"):
        account = db.get(Account, data["account_id"])
        if account is None or account.deleted_at is not None:
            raise AppError("Account not found", code="validation_error")


def find_by_email(db: Session, email: str | None) -> Contact | None:
    email = normalize_email(email)
    if not email:
        return None
    return db.scalar(
        select(Contact)
        .where(Contact.email == email, Contact.deleted_at.is_(None))
        .order_by(Contact.created_at)
        .limit(1)
    )


def create_contact(db: Session, data: dict[str, Any], user: User | None) -> Contact:
    _validate(db, data)
    data = dict(data)
    data["email"] = normalize_email(data.get("email"))
    if data["email"] and find_by_email(db, data["email"]):
        raise Conflict(f"A contact with e-mail {data['email']} already exists")
    if not data.get("data_source"):
        raise AppError("Say where this contact's data came from (NFR-04)", code="validation_error")
    contact = Contact(**{k: v for k, v in data.items() if k in CONTACT_FIELDS and v is not None})
    if user is not None:
        contact.created_by = user.id
        contact.owner_id = contact.owner_id or user.id
    if contact.consent_status == "opted_out":
        contact.do_not_contact = True
    db.add(contact)
    db.commit()
    return contact


def update_contact(db: Session, contact: Contact, changes: dict[str, Any]) -> Contact:
    _validate(db, changes)
    if "email" in changes:
        email = normalize_email(changes["email"])
        other = find_by_email(db, email)
        if email and other is not None and other.id != contact.id:
            raise Conflict(f"Another contact already has e-mail {email}")
        changes = {**changes, "email": email}
    if "data_source" in changes and not changes["data_source"]:
        raise AppError("The data source cannot be empty (NFR-04)", code="validation_error")
    for k, v in changes.items():
        if k in CONTACT_FIELDS:
            setattr(contact, k, v)
    if contact.consent_status == "opted_out":
        contact.do_not_contact = True
    db.commit()
    return contact


def delete_contact(db: Session, contact: Contact) -> None:
    contact.deleted_at = utcnow()
    db.commit()


def search_filter(q: str) -> Any:
    like = f"%{q}%"
    return or_(
        Contact.name.ilike(like),
        Contact.email.ilike(like),
        Contact.designation.ilike(like),
        Contact.phone.ilike(like),
    )


def account_names(db: Session, contacts: list[Contact]) -> list[Contact]:
    ids = {c.account_id for c in contacts if c.account_id}
    names = (
        dict(db.execute(select(Account.id, Account.name).where(Account.id.in_(ids))).all())
        if ids
        else {}
    )
    for c in contacts:
        c.account_name = names.get(c.account_id) if c.account_id else None  # type: ignore[attr-defined]
    return contacts


def known_names(db: Session, limit: int = 5000) -> list[str]:
    """Contact names for the Redactor (Section 7: internal text is redacted before AI)."""
    return list(
        db.scalars(
            select(Contact.name)
            .where(Contact.deleted_at.is_(None), func.length(Contact.name) > 3)
            .limit(limit)
        )
    )


# ------------------------------------------------------------------ interactions (AM-04)
def log_interaction(
    db: Session,
    *,
    account_id: uuid.UUID,
    type_: str,
    occurred_at: datetime | None = None,
    subject: str | None = None,
    body: str = "",
    direction: str | None = None,
    contact_id: uuid.UUID | None = None,
    user: User | None = None,
    external_message_id: str | None = None,
    mailbox_id: uuid.UUID | None = None,
    commit: bool = True,
) -> Interaction:
    if type_ not in INTERACTION_TYPES:
        raise AppError(f"Unknown interaction type '{type_}'", code="validation_error")
    if direction not in (None, "in", "out"):
        raise AppError("Direction must be 'in' or 'out'", code="validation_error")
    account = db.get(Account, account_id)
    if account is None or account.deleted_at is not None:
        raise AppError("Account not found", code="validation_error")
    if contact_id is not None:
        contact = db.get(Contact, contact_id)
        if contact is None or contact.account_id not in (None, account_id):
            raise AppError("The contact does not belong to this account", code="validation_error")
    interaction = Interaction(
        account_id=account_id,
        contact_id=contact_id,
        type=type_,
        direction=direction,
        subject=(subject or "")[:500] or None,
        body=body,
        occurred_at=occurred_at or utcnow(),
        external_message_id=external_message_id,
        mailbox_id=mailbox_id,
        created_by=user.id if user else None,
    )
    db.add(interaction)
    if commit:
        db.commit()
    return interaction


def get_interaction(db: Session, interaction_id: uuid.UUID) -> Interaction:
    item = db.get(Interaction, interaction_id)
    if item is None:
        raise NotFound("Interaction not found")
    return item
