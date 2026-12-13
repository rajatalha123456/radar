"""Accounts (AM-01, AM-04) and the agency link from tenders (TR-13).

The account type comes from the managed `account_types` list (SEC-03) and sectors from
`entity_sectors` (SEC-04).
"""

import re
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.models.accounts import (
    ACCOUNT_STATUSES,
    M9_SIGNAL_TYPES,
    TIERS,
    Account,
    Contact,
    Interaction,
    Opportunity,
    Signal,
    Task,
)
from app.models.core import User
from app.models.sectors import AccountType
from app.services import sector_service

_PREFIXES = ("the ", "office of the ", "office of ")

# Name patterns -> account type slug, tried in order (TR-13: type guessed from the agency name).
_TYPE_RULES: tuple[tuple[str, str], ...] = (
    (r"\bmicro\s?finance\b.*\bbank\b|\bbank\b.*\bmicro\s?finance\b", "microfinance-bank"),
    (r"\b(development finance|dfi)\b", "dfi"),
    (r"\bexchange (company|co)\b", "exchange-company"),
    (r"\bbank\b", "bank"),
    (r"\b(insurance|takaful|assurance)\b", "insurer"),
    (r"\b(securities|brokerage)\b", "broker"),
    (r"\b(university|college|institute of)\b", "university"),
    (r"\bschools?\b", "school"),
    (r"\b(hospital|medical (centre|center|complex))\b", "hospital"),
    (r"\b(pharma|pharmaceuticals?|laboratories)\b", "pharma-company"),
    (r"\b(telecom|mobilink|telenor|jazz|zong|ufone)\b", "telecom-operator"),
    (r"\b(electric supply|power company|gas company|water and sanitation|wasa)\b", "utility"),
    (r"\b(law (firm|associates|chambers)|advocates)\b", "law-firm"),
    (r"\b(authority|board|commission|council|corporation)\b", "autonomous-body"),
)


def normalize_name(name: str) -> str:
    """Lower-case, no punctuation or double spaces: 'The Bank of Punjab.' -> 'bank of punjab'."""
    text = re.sub(r"[^\w\s]", " ", name.lower())
    text = re.sub(r"\s+", " ", text).strip()
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :]
    return text[:300]


def guess_type(name: str) -> str:
    """Account type slug guessed from a public body's name; procurement notices come from public
    bodies, so the fallback is a government department."""
    n = name.lower()
    for pattern, slug in _TYPE_RULES:
        if re.search(pattern, n):
            return slug
    return "government-department"


def _type_id(db: Session, slug: str) -> uuid.UUID | None:
    t = sector_service.account_type_by_slug(db, slug) or sector_service.account_type_by_slug(
        db, "other"
    )
    return t.id if t else None


def find_by_name(db: Session, name: str) -> Account | None:
    return db.scalar(select(Account).where(Account.normalized_name == normalize_name(name)))


def _merged_alias(db: Session, name: str) -> Account | None:
    """A record merged away (AM-10) keeps its old name as '<name>#merged-<id>'."""
    return db.scalar(
        select(Account)
        .where(Account.normalized_name.like(f"{normalize_name(name)}#merged-%"))
        .limit(1)
    )


def find_or_create(
    db: Session,
    name: str,
    *,
    city: str | None = None,
    origin: str = "tender_agency",
    type_slug: str | None = None,
    regulator: str | None = None,
) -> Account:
    account = find_by_name(db, name) or _merged_alias(db, name)
    if account is None:
        account = Account(
            name=name.strip()[:300],
            normalized_name=normalize_name(name),
            account_type_id=_type_id(db, type_slug or guess_type(name)),
            city=city,
            origin=origin,
            regulator=regulator,
        )
        db.add(account)
        db.flush()
    else:
        if account.merged_into_id is not None:  # merged away (AM-10): use the survivor
            target = db.get(Account, account.merged_into_id)
            if target is not None and target.deleted_at is None:
                return target
        if account.deleted_at is not None:
            account.deleted_at = None
    return account


def add_signal(
    db: Session,
    account: Account,
    *,
    signal_type: str,
    ref_type: str,
    ref_id: uuid.UUID,
    summary: str,
    score: int | None = None,
) -> Signal:
    """One signal per referenced record: a second call updates it (e.g. when the score lands)."""
    signal = db.scalar(
        select(Signal).where(
            Signal.account_id == account.id, Signal.ref_type == ref_type, Signal.ref_id == ref_id
        )
    )
    if signal is None:
        signal = Signal(
            account_id=account.id, signal_type=signal_type, ref_type=ref_type, ref_id=ref_id
        )
        db.add(signal)
    signal.summary = summary[:2000]
    signal.score = score
    return signal


# ------------------------------------------------------------------ CRUD (AM-01)
def get_account(db: Session, account_id: uuid.UUID) -> Account:
    account = db.get(Account, account_id)
    if account is None or account.deleted_at is not None:
        raise NotFound("Account not found")
    return account


def _validate(db: Session, data: dict[str, Any]) -> None:
    if data.get("status") and data["status"] not in ACCOUNT_STATUSES:
        raise AppError(f"Unknown status '{data['status']}'", code="validation_error")
    if data.get("tier") and data["tier"] not in TIERS:
        raise AppError("Tier must be A, B or C", code="validation_error")
    if data.get("owner_id") and db.get(User, data["owner_id"]) is None:
        raise AppError("Owner not found", code="validation_error")


def _apply_type(db: Session, account: Account, slug: str | None) -> None:
    if slug is None:
        return
    t = sector_service.account_type_by_slug(db, slug)
    if t is None:
        raise AppError(f"Unknown account type '{slug}'", code="unknown_account_type")
    account.account_type_id = t.id


EDITABLE = (
    "regulator",
    "city",
    "country",
    "website",
    "tier",
    "status",
    "owner_id",
    "parent_account_id",
    "confidential",
    "notes",
    "tags",
)


def create_account(db: Session, data: dict[str, Any], user: User) -> Account:
    _validate(db, data)
    key = normalize_name(data["name"])
    existing = db.scalar(select(Account).where(Account.normalized_name == key))
    if existing is not None and existing.deleted_at is None:
        raise Conflict(f"An account named '{existing.name}' already exists")
    if existing is not None:  # a deleted account with the same name comes back
        account = existing
        account.deleted_at = None
    else:
        account = Account(name=data["name"].strip()[:300], normalized_name=key, origin="manual")
        db.add(account)
    account.created_by = user.id
    _apply_type(db, account, data.get("type") or "other")
    for k in EDITABLE:
        if k in data and data[k] is not None:
            setattr(account, k, data[k])
    if account.owner_id is None:
        account.owner_id = user.id
    db.flush()
    if data.get("sectors") is not None:
        sector_service.set_sectors(db, "account", account.id, data["sectors"])
    db.commit()
    return account


def update_account(db: Session, account: Account, changes: dict[str, Any]) -> Account:
    _validate(db, changes)
    if "name" in changes and changes["name"] and changes["name"] != account.name:
        key = normalize_name(changes["name"])
        clash = db.scalar(
            select(Account.id).where(Account.normalized_name == key, Account.id != account.id)
        )
        if clash:
            raise Conflict("Another account already has this name")
        account.name = changes["name"].strip()[:300]
        account.normalized_name = key
    if changes.get("parent_account_id") == account.id:
        raise AppError("An account cannot be its own parent", code="validation_error")
    _apply_type(db, account, changes.get("type"))
    for k in EDITABLE:
        if k in changes:
            setattr(account, k, changes[k])
    if changes.get("sectors") is not None:
        sector_service.set_sectors(db, "account", account.id, changes["sectors"])
    db.commit()
    return account


def delete_account(db: Session, account: Account) -> None:
    account.deleted_at = utcnow()
    db.commit()


def search_filter(q: str) -> Any:
    like = f"%{q}%"
    return or_(Account.name.ilike(like), Account.city.ilike(like), Account.website.ilike(like))


def decorate(db: Session, accounts: list[Account]) -> list[Account]:
    """Add type slug/name, sectors and counts as plain attributes for the API schemas."""
    types = sector_service.account_types_by_id(db)
    sector_service.attach(db, "account", accounts)
    ids = [a.id for a in accounts]
    open_opps: dict[uuid.UUID, int] = {}
    contacts: dict[uuid.UUID, int] = {}
    if ids:
        open_opps = dict(
            db.execute(
                select(Opportunity.account_id, func.count())
                .where(
                    Opportunity.account_id.in_(ids),
                    Opportunity.deleted_at.is_(None),
                    Opportunity.stage.not_in(("won", "lost")),
                )
                .group_by(Opportunity.account_id)
            ).all()
        )
        contacts = dict(
            db.execute(
                select(Contact.account_id, func.count())
                .where(Contact.account_id.in_(ids), Contact.deleted_at.is_(None))
                .group_by(Contact.account_id)
            ).all()  # type: ignore[arg-type]
        )
    for a in accounts:
        t: AccountType | None = types.get(a.account_type_id) if a.account_type_id else None
        a.type = t.slug if t else "other"  # type: ignore[attr-defined]
        a.type_name = t.name if t else "Other"  # type: ignore[attr-defined]
        a.open_opportunities = open_opps.get(a.id, 0)  # type: ignore[attr-defined]
        a.contact_count = contacts.get(a.id, 0)  # type: ignore[attr-defined]
    return accounts


# ------------------------------------------------------------------ timeline (AM-04)
def _signal_link(signal: Signal) -> str | None:
    if signal.ref_type == "tender" and signal.ref_id:
        return f"/tenders/{signal.ref_id}"
    if signal.ref_type == "regulatory_item" and signal.ref_id:
        return f"/regulatory/{signal.ref_id}"
    if signal.signal_type in M9_SIGNAL_TYPES:
        return f"/signals?id={signal.id}"
    return None


def timeline(
    db: Session,
    account: Account,
    *,
    contact_id: uuid.UUID | None = None,
    limit: int = 100,
    before: datetime | None = None,
) -> list[dict[str, Any]]:
    """Interactions and signals of an account (or one contact), newest first."""
    iq = select(Interaction).where(Interaction.account_id == account.id)
    if contact_id:
        iq = iq.where(Interaction.contact_id == contact_id)
    if before:
        iq = iq.where(Interaction.occurred_at < before)
    interactions = list(db.scalars(iq.order_by(Interaction.occurred_at.desc()).limit(limit)))
    signals: list[Signal] = []
    if contact_id is None:
        sq = select(Signal).where(Signal.account_id == account.id)
        if before:
            sq = sq.where(Signal.created_at < before)
        signals = list(db.scalars(sq.order_by(Signal.created_at.desc()).limit(limit)))
    names = {}
    contact_ids = {i.contact_id for i in interactions if i.contact_id}
    if contact_ids:
        names = dict(
            db.execute(select(Contact.id, Contact.name).where(Contact.id.in_(contact_ids))).all()
        )
    items: list[dict[str, Any]] = [
        {
            "id": i.id,
            "kind": "interaction",
            "type": i.type,
            "direction": i.direction,
            "title": i.subject or i.type.capitalize(),
            "body": i.body[:4000],
            "occurred_at": i.occurred_at,
            "contact_id": i.contact_id,
            "contact_name": names.get(i.contact_id) if i.contact_id else None,
            "score": None,
            "link": None,
        }
        for i in interactions
    ]
    items += [
        {
            "id": s.id,
            "kind": "signal",
            "type": s.signal_type,
            "direction": None,
            "title": s.summary[:200],
            "body": s.summary,
            "occurred_at": s.created_at,
            "contact_id": None,
            "contact_name": None,
            "score": s.score,
            "link": _signal_link(s),
        }
        for s in signals
    ]
    items.sort(key=lambda x: x["occurred_at"], reverse=True)
    return items[:limit]


def open_tasks(db: Session, account: Account) -> list[Task]:
    """Tasks on the account and on its contacts and opportunities."""
    contact_ids = list(db.scalars(select(Contact.id).where(Contact.account_id == account.id)))
    opp_ids = list(db.scalars(select(Opportunity.id).where(Opportunity.account_id == account.id)))
    conds = [(Task.entity_type == "account") & (Task.entity_id == account.id)]
    if contact_ids:
        conds.append((Task.entity_type == "contact") & Task.entity_id.in_(contact_ids))
    if opp_ids:
        conds.append((Task.entity_type == "opportunity") & Task.entity_id.in_(opp_ids))
    return list(
        db.scalars(
            select(Task)
            .where(or_(*conds), Task.status == "open")
            .order_by(Task.due_at.asc().nulls_last())
        )
    )
