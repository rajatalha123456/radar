"""Private-sector signals (M9: SG-02, SG-05, SG-06, SG-07).

A signal is stored once per source item (dedupe hash), inherits its source's sectors and gets
keyword sectors, then the AI `signal_score` step (signal_ai) scores it. After scoring, a real
signal is linked to an account (found by name, or created with the AI's sector and account
type) and shows on that account's timeline. Signals at or above the threshold (default 70)
alert the sector owners and create one task, once.

Inbox actions (SG-06): create an opportunity, add the company to a product's lead list
(Product Lane), or dismiss with a reason; reasons are kept to tune scoring.
"""

import hashlib
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.models.accounts import (
    M9_SIGNAL_TYPES,
    Account,
    Opportunity,
    ProductLead,
    Signal,
)
from app.models.core import Source, User
from app.models.kb import KBItem
from app.services import (
    account_service,
    notification_service,
    pipeline_service,
    sector_service,
    settings_service,
)

DEFAULT_THRESHOLD = 70


def _enqueue_ai_default(signal_id: uuid.UUID) -> None:
    from app.workers.tasks import process_signal

    process_signal.apply_async(args=[str(signal_id)], queue="ai")


# Replaced in tests so the AI step runs inline.
enqueue_ai: Callable[[uuid.UUID], None] = _enqueue_ai_default


def dedupe_hash(source_key: str, url: str | None, text: str) -> str:
    basis = url or " ".join(text.lower().split())[:500]
    return hashlib.sha256(f"{source_key}|{basis}".encode()).hexdigest()


def find_by_hash(db: Session, value: str) -> Signal | None:
    return db.scalar(select(Signal).where(Signal.dedupe_hash == value))


def get_signal(db: Session, signal_id: uuid.UUID) -> Signal:
    signal = db.get(Signal, signal_id)
    if signal is None or signal.signal_type not in M9_SIGNAL_TYPES:
        raise NotFound("Signal not found")
    return signal


def threshold(db: Session) -> int:
    return int(settings_service.get(db, "thresholds").get("signal_alert_score", DEFAULT_THRESHOLD))


# ------------------------------------------------------------------ create (SG-02, SG-07)
def create_signal(
    db: Session,
    *,
    signal_type: str,
    title: str,
    text: str,
    url: str | None = None,
    published_at: datetime | None = None,
    company: str | None = None,
    city: str | None = None,
    source: Source | None = None,
    origin: str = "manual",
    user: User | None = None,
    account: Account | None = None,
    sectors: list[str] | None = None,
    hash_value: str | None = None,
    commit: bool = True,
) -> Signal:
    if signal_type not in M9_SIGNAL_TYPES:
        raise AppError(f"Unknown signal type '{signal_type}'", code="validation_error")
    signal = Signal(
        signal_type=signal_type,
        title=(title or "Untitled signal")[:500],
        summary=(title or "")[:2000],
        raw_text=text or "",
        url=url,
        published_at=published_at,
        company_name=(company or None) and company[:300],
        city=city,
        source_id=source.id if source else None,
        origin=origin,
        ai_status="pending",
        status="new",
        dedupe_hash=hash_value,
        created_by=user.id if user else None,
    )
    db.add(signal)
    db.flush()
    if account is None and company:
        account = account_service.find_or_create(db, company, city=city, origin="signal")
    if account is not None:
        signal.account_id = account.id
    if sectors:
        sector_service.set_sectors(db, "signal", signal.id, sectors)
    else:
        if source is not None:
            inherited = sector_service.get_sectors(db, "source", source.id)
            sector_service.add_sectors(db, "signal", signal.id, inherited, "source")
        found = sector_service.match_sectors(db, f"{title} {text[:2000]}")
        sector_service.add_sectors(db, "signal", signal.id, found, "keyword")
    if commit:
        db.commit()
    return signal


# ------------------------------------------------------------------ after the AI (SG-05)
def after_ai(db: Session, signal: Signal, out: dict[str, Any]) -> None:
    """Link or create the account, tag it, then alert and create a task when the score is high."""
    if not out.get("is_signal"):
        return
    if signal.account_id is None and (signal.company_name or out.get("company")):
        name = str(signal.company_name or out.get("company"))
        type_slug = out.get("account_type") if _valid_type(db, out.get("account_type")) else None
        account = account_service.find_or_create(
            db, name, city=signal.city or out.get("city"), origin="signal", type_slug=type_slug
        )
        signal.account_id = account.id
        signal.company_name = signal.company_name or name[:300]
        sectors = sector_service.get_sectors(db, "signal", signal.id)
        if sectors and not sector_service.has_user_tags(db, "account", account.id):
            sector_service.add_sectors(db, "account", account.id, sectors, "ai")
    db.commit()
    if (signal.opportunity_score or 0) >= threshold(db) and signal.alerted_at is None:
        alert_and_task(db, signal)


def _valid_type(db: Session, slug: Any) -> bool:
    return bool(slug) and sector_service.account_type_by_slug(db, str(slug)) is not None


def recipients(db: Session, signal: Signal) -> list[User]:
    return sector_service.recipients(db, sector_service.get_sectors(db, "signal", signal.id))


def alert_and_task(db: Session, signal: Signal) -> int:
    people = recipients(db, signal)
    account = db.get(Account, signal.account_id) if signal.account_id else None
    name = account.name if account else (signal.company_name or "an unlinked company")
    assignee = (account.owner_id if account else None) or (people[0].id if people else None)
    if assignee is not None:
        pipeline_service.create_task(
            db,
            {
                "title": f"Follow up signal: {name} — {signal.likely_need or signal.title}"[:300],
                "description": (
                    f"{signal.title}\n\n{signal.reason or ''}\n\nOpening line: "
                    f"{signal.opening_line or '-'}"
                ).strip(),
                "due_at": utcnow() + timedelta(days=3),
                "priority": "high" if (signal.opportunity_score or 0) >= 85 else "normal",
                "assignee_id": assignee,
                "entity_type": "signal",
                "entity_id": signal.id,
            },
            None,
            commit=False,
        )
    signal.alerted_at = utcnow()
    db.commit()
    sent = notification_service.notify_many(
        db,
        people,
        event_type="signal_alert",
        title=f"Signal scored {signal.opportunity_score}: {name} — {signal.title}"[:300],
        body=(signal.reason or "")[:500],
        link=f"/signals?id={signal.id}",
        dedupe_key=f"signal_alert:{signal.id}",
    )
    return sent


# ------------------------------------------------------------------ inbox actions (SG-06)
def _require_open(signal: Signal) -> None:
    if signal.status != "new":
        raise Conflict(f"This signal is already {signal.status}")


def _require_account(db: Session, signal: Signal) -> Account:
    account = db.get(Account, signal.account_id) if signal.account_id else None
    if account is None or account.deleted_at is not None:
        raise AppError(
            "Link the signal to an account first", code="account_required", status_code=400
        )
    return account


def _actioned(signal: Signal, user: User) -> None:
    signal.status = "actioned"
    signal.actioned_at = utcnow()
    signal.actioned_by = user.id


def link_account(
    db: Session, signal: Signal, account_id: uuid.UUID | None, name: str | None
) -> Signal:
    if account_id:
        account = account_service.get_account(db, account_id)
    elif name and name.strip():
        account = account_service.find_or_create(
            db, name.strip(), city=signal.city, origin="signal"
        )
    else:
        raise AppError("Give an account or a company name", code="validation_error")
    signal.account_id = account.id
    signal.company_name = signal.company_name or account.name
    db.commit()
    return signal


def create_opportunity(
    db: Session, signal: Signal, data: dict[str, Any], user: User
) -> Opportunity:
    _require_open(signal)
    account = _require_account(db, signal)
    opp = pipeline_service.create_opportunity(
        db,
        {
            "account_id": account.id,
            "title": data.get("title")
            or f"{signal.likely_need or 'Opportunity'}: {account.name}"[:300],
            "source": "signal",
            "value": data.get("value"),
            "currency": data.get("currency") or "PKR",
            "ref_type": "signal",
            "ref_id": signal.id,
            "sectors": sector_service.get_sectors(db, "signal", signal.id) or None,
        },
        user,
    )
    signal.opportunity_id = opp.id
    _actioned(signal, user)
    db.commit()
    return opp


def products(db: Session) -> list[KBItem]:
    return list(
        db.scalars(
            select(KBItem)
            .where(KBItem.type == "product", KBItem.deleted_at.is_(None))
            .order_by(KBItem.title)
        )
    )


def add_to_product_lane(
    db: Session, signal: Signal, product_kb_id: uuid.UUID, user: User
) -> ProductLead:
    _require_open(signal)
    account = _require_account(db, signal)
    product = db.get(KBItem, product_kb_id)
    if product is None or product.deleted_at is not None or product.type != "product":
        raise AppError("Choose a product from the knowledge base", code="validation_error")
    exists = db.scalar(
        select(ProductLead).where(
            ProductLead.product_kb_id == product.id, ProductLead.account_id == account.id
        )
    )
    if exists is not None:
        raise Conflict(f"{account.name} is already on the {product.title} list")
    lead = ProductLead(
        product_kb_id=product.id,
        account_id=account.id,
        fit_score=signal.opportunity_score,
        signal_id=signal.id,
        notes=signal.opening_line,
        source="signal",
    )
    db.add(lead)
    _actioned(signal, user)
    db.commit()
    return lead


def dismiss(db: Session, signal: Signal, reason: str, user: User) -> Signal:
    _require_open(signal)
    if len(reason.strip()) < 3:
        raise AppError("Say why the signal is dismissed", code="validation_error")
    signal.status = "dismissed"
    signal.dismiss_reason = reason.strip()[:1000]
    signal.actioned_at = utcnow()
    signal.actioned_by = user.id
    db.commit()
    return signal


def reopen(db: Session, signal: Signal) -> Signal:
    signal.status = "new"
    signal.dismiss_reason = None
    signal.actioned_at = None
    signal.actioned_by = None
    db.commit()
    return signal


def search_filter(q: str) -> Any:
    like = f"%{q}%"
    return or_(
        Signal.title.ilike(like),
        Signal.company_name.ilike(like),
        Signal.raw_text.ilike(like),
        Signal.likely_need.ilike(like),
    )


def decorate(db: Session, signals: list[Signal]) -> list[Signal]:
    """Account and source names plus sector slugs, for the list and detail views."""
    account_ids = {s.account_id for s in signals if s.account_id}
    source_ids = {s.source_id for s in signals if s.source_id}
    names = (
        dict(db.execute(select(Account.id, Account.name).where(Account.id.in_(account_ids))).all())
        if account_ids
        else {}
    )
    sources = (
        dict(db.execute(select(Source.id, Source.name).where(Source.id.in_(source_ids))).all())
        if source_ids
        else {}
    )
    sector_service.attach(db, "signal", signals)
    for s in signals:
        account_name = names.get(s.account_id) if s.account_id else None
        source_name = sources.get(s.source_id) if s.source_id else None
        s.account_name = account_name  # type: ignore[attr-defined]
        s.source_name = source_name  # type: ignore[attr-defined]
    return signals
