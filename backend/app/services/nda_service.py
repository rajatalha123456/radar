"""NDAs (AA-04): filled from the NovuLabs DOCX template with the account, the contact and the
company profile. Status: draft -> sent -> signed. A signed copy can be uploaded; signing moves
the opportunity to the NDA signed stage. Sending is done by a person, outside the system."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, NotFound
from app.models.accounts import Account, Contact, Opportunity
from app.models.assist import Nda
from app.models.core import User
from app.services import business_days, documents, file_service, pipeline_service, settings_service

FIELD_KEYS = tuple(documents.SAMPLE_CONTEXT["nda"].keys())


def get_nda(db: Session, nda_id: uuid.UUID) -> Nda:
    nda = db.get(Nda, nda_id)
    if nda is None:
        raise NotFound("NDA not found")
    return nda


def list_ndas(db: Session, opp_id: uuid.UUID) -> list[Nda]:
    return list(
        db.scalars(select(Nda).where(Nda.opportunity_id == opp_id).order_by(Nda.created_at.desc()))
    )


def default_fields(db: Session, opp: Opportunity) -> dict[str, Any]:
    account = db.get(Account, opp.account_id) if opp.account_id else None
    contact = db.get(Contact, opp.primary_contact_id) if opp.primary_contact_id else None
    if contact is None and account is not None:
        contact = db.scalar(
            select(Contact)
            .where(Contact.account_id == account.id, Contact.merged_into_id.is_(None))
            .order_by(Contact.created_at.asc())
            .limit(1)
        )
    company = settings_service.get(db, "company_profile")
    cfg = settings_service.get(db, "architect_assist")
    return {
        "date": utcnow().astimezone(business_days.PKT).strftime("%d %B %Y"),
        "company_name": company.get("name", "NovuLabs"),
        "company_address": company.get("address", ""),
        "client_name": account.name if account else opp.title,
        "client_city": (account.city if account else None) or "",
        "purpose": f"a possible engagement: {opp.title}",
        "term_years": cfg.get("nda_term_years", 2),
        "jurisdiction": "Pakistan",
        "signatory": cfg.get("nda_signatory", "[TO CONFIRM] Name, Title"),
        "contact_name": contact.name if contact else "[CLIENT SIGNATORY]",
        "contact_title": (contact.designation if contact else None) or "",
        "contact_email": (contact.email if contact else None) or "",
    }


def generate(
    db: Session, opp: Opportunity, user: User, overrides: dict[str, Any] | None = None
) -> Nda:
    """POST /opportunities/{id}/nda: a new draft NDA DOCX."""
    fields = default_fields(db, opp)
    for key, value in (overrides or {}).items():
        if key in FIELD_KEYS and value is not None:
            fields[key] = value
    docx = documents.render(documents.template_bytes(db, "nda"), fields)
    stored = documents.save_docx(db, docx, f"NDA - {fields['client_name']}.docx")
    nda = Nda(
        opportunity_id=opp.id, file_id=stored.id, status="draft", fields=fields, created_by=user.id
    )
    db.add(nda)
    db.commit()
    return nda


def set_status(db: Session, nda: Nda, status: str, user: User) -> Nda:
    order = ("draft", "sent", "signed")
    if status not in order:
        raise AppError(f"Unknown NDA status '{status}'", code="validation_error")
    if order.index(status) < order.index(nda.status):
        raise AppError(f"The NDA is already {nda.status}", code="invalid_state")
    if status == "sent" and nda.sent_at is None:
        nda.sent_at = utcnow()
    if status == "signed":
        nda.sent_at = nda.sent_at or utcnow()
        nda.signed_at = nda.signed_at or utcnow()
    nda.status = status
    db.flush()
    if status == "signed":
        opp = pipeline_service.get_opportunity(db, nda.opportunity_id)
        pipeline_service.advance_stage(db, opp, "nda_signed", user)
    db.commit()
    return nda


def attach_signed(db: Session, nda: Nda, data: bytes, filename: str, user: User) -> Nda:
    stored = file_service.save_upload(db, data, filename)
    if stored.mime_type not in (
        "application/pdf",
        file_service.DOCX_MIME,
        "image/png",
        "image/jpeg",
    ):
        raise AppError(
            "Upload the signed NDA as PDF, DOCX or an image", code="unsupported_file_type"
        )
    nda.signed_file_id = stored.id
    return set_status(db, nda, "signed", user)
