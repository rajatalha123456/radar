"""Sector configuration (SEC-01..SEC-03) and mailboxes (AM-09).

Everyone logged in reads sectors and account types (forms and filters need them); only
Settings W (Admin) changes them. Mailboxes are Settings R / W.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser, require
from app.core.errors import AppError
from app.core.permissions import Area, Level
from app.models.accounts import Account
from app.models.core import User
from app.models.mail import Mailbox
from app.schemas.regulatory import (
    AccountTypeCreate,
    AccountTypeOut,
    AccountTypeUpdate,
    MailboxCreate,
    MailboxOut,
    MailboxUpdate,
    OwnerIn,
    OwnerOut,
    SectorCreate,
    SectorOut,
    SectorUpdate,
)
from app.schemas.system import MailTestOut, SmtpStatusOut
from app.services import mail_check_service, mailbox_service, sector_service

router = APIRouter(tags=["sectors"])

SettingsReader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]
SettingsWriter = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]


def _sector_out(sector: object, owners: dict[uuid.UUID, list[uuid.UUID]]) -> SectorOut:
    out = SectorOut.model_validate(sector)
    out.owner_ids = owners.get(out.id, [])
    return out


@router.get("/sectors", response_model=list[SectorOut])
def list_sectors(_: CurrentUser, db: DB, active_only: bool = False) -> list[SectorOut]:
    owners = sector_service.owner_counts(db)
    return [
        _sector_out(s, owners) for s in sector_service.list_sectors(db, active_only=active_only)
    ]


@router.post("/sectors", response_model=SectorOut, status_code=201)
def create_sector(body: SectorCreate, _: SettingsWriter, db: DB) -> SectorOut:
    return _sector_out(sector_service.create_sector(db, body.model_dump()), {})


@router.patch("/sectors/{sector_id}", response_model=SectorOut)
def update_sector(sector_id: uuid.UUID, body: SectorUpdate, _: SettingsWriter, db: DB) -> SectorOut:
    sector = sector_service.get_sector(db, sector_id)
    sector = sector_service.update_sector(db, sector, body.model_dump(exclude_unset=True))
    return _sector_out(sector, sector_service.owner_counts(db))


@router.get("/sectors/{sector_id}/owners", response_model=list[OwnerOut])
def sector_owners(sector_id: uuid.UUID, _: CurrentUser, db: DB) -> list[OwnerOut]:
    sector = sector_service.get_sector(db, sector_id)
    return [OwnerOut.model_validate(u) for u in sector_service.owners_of(db, sector)]


@router.post("/sectors/{sector_id}/owners", response_model=list[OwnerOut])
def add_owner(sector_id: uuid.UUID, body: OwnerIn, _: SettingsWriter, db: DB) -> list[OwnerOut]:
    sector = sector_service.get_sector(db, sector_id)
    return [OwnerOut.model_validate(u) for u in sector_service.add_owner(db, sector, body.user_id)]


@router.delete("/sectors/{sector_id}/owners/{user_id}", response_model=list[OwnerOut])
def remove_owner(
    sector_id: uuid.UUID, user_id: uuid.UUID, _: SettingsWriter, db: DB
) -> list[OwnerOut]:
    sector = sector_service.get_sector(db, sector_id)
    return [OwnerOut.model_validate(u) for u in sector_service.remove_owner(db, sector, user_id)]


# ------------------------------------------------------------------ account types (SEC-03)
def _type_counts(db: DB) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(Account.account_type_id, func.count())
        .where(Account.deleted_at.is_(None), Account.account_type_id.is_not(None))
        .group_by(Account.account_type_id)
    )
    return {type_id: n for type_id, n in rows if type_id is not None}


def _type_out(item: object, counts: dict[uuid.UUID, int]) -> AccountTypeOut:
    out = AccountTypeOut.model_validate(item)
    out.account_count = counts.get(out.id, 0)
    return out


@router.get("/account-types", response_model=list[AccountTypeOut])
def list_account_types(_: CurrentUser, db: DB, active_only: bool = False) -> list[AccountTypeOut]:
    counts = _type_counts(db)
    return [
        _type_out(t, counts) for t in sector_service.list_account_types(db, active_only=active_only)
    ]


@router.post("/account-types", response_model=AccountTypeOut, status_code=201)
def create_account_type(body: AccountTypeCreate, _: SettingsWriter, db: DB) -> AccountTypeOut:
    return _type_out(sector_service.create_account_type(db, body.model_dump()), {})


@router.patch("/account-types/{type_id}", response_model=AccountTypeOut)
def update_account_type(
    type_id: uuid.UUID, body: AccountTypeUpdate, _: SettingsWriter, db: DB
) -> AccountTypeOut:
    from app.models.sectors import AccountType

    item = db.get(AccountType, type_id)
    if item is None:
        raise AppError("Account type not found", code="not_found", status_code=404)
    item = sector_service.update_account_type(db, item, body.model_dump(exclude_unset=True))
    return _type_out(item, _type_counts(db))


# ------------------------------------------------------------------ mailboxes (AM-09)
def _mailbox_out(box: Mailbox) -> MailboxOut:
    out = MailboxOut.model_validate(box)
    out.password_set = mailbox_service.has_password(box)
    return out


@router.get("/mailboxes", response_model=list[MailboxOut])
def list_mailboxes(_: SettingsReader, db: DB) -> list[MailboxOut]:
    return [_mailbox_out(b) for b in db.scalars(select(Mailbox).order_by(Mailbox.email))]


@router.post("/mailboxes", response_model=MailboxOut, status_code=201)
def create_mailbox(body: MailboxCreate, _: SettingsWriter, db: DB) -> MailboxOut:
    return _mailbox_out(mailbox_service.create_mailbox(db, body.model_dump()))


@router.patch("/mailboxes/{mailbox_id}", response_model=MailboxOut)
def update_mailbox(
    mailbox_id: uuid.UUID, body: MailboxUpdate, _: SettingsWriter, db: DB
) -> MailboxOut:
    box = mailbox_service.get_mailbox(db, mailbox_id)
    return _mailbox_out(
        mailbox_service.update_mailbox(db, box, body.model_dump(exclude_unset=True))
    )


@router.post("/mailboxes/{mailbox_id}/poll", response_model=dict[str, int])
def poll_mailbox(mailbox_id: uuid.UUID, _: SettingsWriter, db: DB) -> dict[str, int]:
    """Read the mailbox now (the same work the 5-minute job does)."""
    box = mailbox_service.get_mailbox(db, mailbox_id)
    try:
        read, logged = mailbox_service.poll_mailbox(db, box)
    except Exception as exc:
        db.rollback()
        box.last_error = mailbox_service.failure_message(box, exc)
        db.commit()
        raise AppError(
            f"Could not read the mailbox. {box.last_error}", code="mailbox_error", status_code=502
        ) from exc
    return {"read": read, "logged": logged}


@router.post("/mailboxes/{mailbox_id}/test", response_model=MailTestOut)
def test_mailbox(mailbox_id: uuid.UUID, _: SettingsWriter, db: DB) -> MailTestOut:
    """ENG-02: log in over IMAP and open the folders; no message is read or changed."""
    box = mailbox_service.get_mailbox(db, mailbox_id)
    return MailTestOut(ok=True, message=mailbox_service.test_connection(db, box))


# ------------------------------------------------------------------ alert e-mail (ENG-02)
@router.get("/mail/smtp", response_model=SmtpStatusOut)
def smtp_status(_: SettingsReader, db: DB) -> SmtpStatusOut:
    """Alert e-mail settings from .env (never the password), the hourly limit and the last
    failure, for Admin -> Mailboxes."""
    return SmtpStatusOut.model_validate(mail_check_service.smtp_status(db))


@router.post("/mail/smtp/test", response_model=MailTestOut)
def smtp_test(user: SettingsWriter, db: DB) -> MailTestOut:
    """ENG-02: send a test alert e-mail to the Admin now, without the queue, and say plainly
    what failed (for example a wrong password)."""
    return MailTestOut(ok=True, message=mail_check_service.send_test(db, user))
