"""CSV export of lists and chart data (AN-03).

`GET /export/{entity}.csv` streams one list with the same permission as the list screen: the
entity's area must grant Read. Every export is written to the audit log (who, what, filters,
row count). Cells that start with = + - @ (or a tab/CR) are prefixed with a quote so a
spreadsheet never runs them as a formula (CSV injection).

Filters shared by every list: `q` (the list's search), `status` (stage or status column),
`created_from` / `created_to` (Pakistan dates, both included). Rows are capped at
`MAX_ROWS`; a capped file ends with a note row.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, aliased

from app.core import audit
from app.core.errors import AppError, NotFound
from app.core.permissions import Area
from app.models.accounts import Account, Contact, Opportunity, ProductLead, Signal, Task
from app.models.assist import Inquiry, Proposal
from app.models.content import ContentItem
from app.models.core import Source, User
from app.models.kb import KBItem
from app.models.outreach import OutreachMessage, Suppression
from app.models.regulatory import RegulatoryItem
from app.models.tenders import Tender
from app.services import (
    account_service,
    analytics_service,
    contact_service,
    inquiry_service,
    pipeline_service,
    regulatory_service,
    signal_service,
    tender_service,
)
from app.services.tender_service import PKT

MAX_ROWS = 50_000
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class ListSpec:
    area: Area
    model: Any
    columns: list[tuple[str, Any]]
    joins: list[tuple[Any, Any]] = field(default_factory=list)
    search: Callable[[str], Any] | None = None
    status_col: Any = None
    date_col: Any = None
    order: Any = None
    soft_delete: bool = True


Owner = aliased(User)
Assignee = aliased(User)
Product = aliased(KBItem)


def _lists() -> dict[str, ListSpec]:
    return {
        "tenders": ListSpec(
            Area.TENDERS,
            Tender,
            [
                ("title", Tender.title),
                ("agency", Tender.agency_name),
                ("reference_no", Tender.reference_no),
                ("source", Source.name),
                ("stage", Tender.stage),
                ("score", Tender.score),
                ("it_related", Tender.is_it_related),
                ("category", Tender.category),
                ("published_at", Tender.published_at),
                ("closing_at", Tender.closing_at),
                ("tender_fee", Tender.tender_fee),
                ("bid_security", Tender.bid_security),
                ("currency", Tender.currency),
                ("method", Tender.method),
                ("location", Tender.location),
                ("decision", Tender.decision),
                ("owner", Owner.name),
                ("url", Tender.url),
                ("found_at", Tender.created_at),
                ("id", Tender.id),
            ],
            joins=[(Source, Source.id == Tender.source_id), (Owner, Owner.id == Tender.owner_id)],
            search=tender_service.search_filter,
            status_col=Tender.stage,
            date_col=Tender.created_at,
            order=Tender.created_at.desc(),
        ),
        "regulatory": ListSpec(
            Area.REGULATORY,
            RegulatoryItem,
            [
                ("regulator", RegulatoryItem.regulator),
                ("ref_no", RegulatoryItem.ref_no),
                ("title", RegulatoryItem.title),
                ("published_at", RegulatoryItem.published_at),
                ("opportunity_score", RegulatoryItem.opportunity_score),
                ("status", RegulatoryItem.status),
                ("summary", RegulatoryItem.summary),
                ("url", RegulatoryItem.url),
                ("found_at", RegulatoryItem.created_at),
                ("id", RegulatoryItem.id),
            ],
            search=regulatory_service.search_filter,
            status_col=RegulatoryItem.status,
            date_col=RegulatoryItem.created_at,
            order=RegulatoryItem.created_at.desc(),
        ),
        "accounts": ListSpec(
            Area.ACCOUNTS,
            Account,
            [
                ("name", Account.name),
                ("status", Account.status),
                ("tier", Account.tier),
                ("regulator", Account.regulator),
                ("city", Account.city),
                ("country", Account.country),
                ("website", Account.website),
                ("warmth_score", Account.warmth_score),
                ("next_best_action", Account.next_best_action),
                ("confidential", Account.confidential),
                ("owner", Owner.name),
                ("created_at", Account.created_at),
                ("id", Account.id),
            ],
            joins=[(Owner, Owner.id == Account.owner_id)],
            search=account_service.search_filter,
            status_col=Account.status,
            date_col=Account.created_at,
            order=Account.name,
        ),
        "contacts": ListSpec(
            Area.ACCOUNTS,
            Contact,
            [
                ("name", Contact.name),
                ("designation", Contact.designation),
                ("account", Account.name),
                ("email", Contact.email),
                ("phone", Contact.phone),
                ("buying_role", Contact.buying_role),
                ("data_source", Contact.data_source),
                ("consent_status", Contact.consent_status),
                ("do_not_contact", Contact.do_not_contact),
                ("created_at", Contact.created_at),
                ("id", Contact.id),
            ],
            joins=[(Account, Account.id == Contact.account_id)],
            search=contact_service.search_filter,
            status_col=Contact.consent_status,
            date_col=Contact.created_at,
            order=Contact.name,
        ),
        "opportunities": ListSpec(
            Area.ACCOUNTS,
            Opportunity,
            [
                ("title", Opportunity.title),
                ("account", Account.name),
                ("stage", Opportunity.stage),
                ("value", Opportunity.value),
                ("currency", Opportunity.currency),
                ("probability", Opportunity.probability),
                ("expected_close", Opportunity.expected_close),
                ("source", Opportunity.source),
                ("owner", Owner.name),
                ("lost_reason", Opportunity.lost_reason),
                ("closed_at", Opportunity.closed_at),
                ("created_at", Opportunity.created_at),
                ("id", Opportunity.id),
            ],
            joins=[
                (Account, Account.id == Opportunity.account_id),
                (Owner, Owner.id == Opportunity.owner_id),
            ],
            search=pipeline_service.search_filter,
            status_col=Opportunity.stage,
            date_col=Opportunity.created_at,
            order=Opportunity.created_at.desc(),
        ),
        "tasks": ListSpec(
            Area.ACCOUNTS,
            Task,
            [
                ("title", Task.title),
                ("status", Task.status),
                ("priority", Task.priority),
                ("due_at", Task.due_at),
                ("assignee", Assignee.name),
                ("entity_type", Task.entity_type),
                ("completed_at", Task.completed_at),
                ("created_at", Task.created_at),
                ("id", Task.id),
            ],
            joins=[(Assignee, Assignee.id == Task.assignee_id)],
            search=lambda q: Task.title.ilike(f"%{q}%"),
            status_col=Task.status,
            date_col=Task.created_at,
            order=Task.created_at.desc(),
            soft_delete=False,
        ),
        "signals": ListSpec(
            Area.ACCOUNTS,
            Signal,
            [
                ("type", Signal.signal_type),
                ("title", Signal.title),
                ("company", Signal.company_name),
                ("account", Account.name),
                ("city", Signal.city),
                ("opportunity_score", Signal.opportunity_score),
                ("likely_need", Signal.likely_need),
                ("status", Signal.status),
                ("dismiss_reason", Signal.dismiss_reason),
                ("published_at", Signal.published_at),
                ("url", Signal.url),
                ("found_at", Signal.created_at),
                ("id", Signal.id),
            ],
            joins=[(Account, Account.id == Signal.account_id)],
            search=signal_service.search_filter,
            status_col=Signal.status,
            date_col=Signal.created_at,
            order=Signal.created_at.desc(),
            soft_delete=False,
        ),
        "inquiries": ListSpec(
            Area.ARCHITECT_ASSIST,
            Inquiry,
            [
                ("received_at", Inquiry.received_at),
                ("channel", Inquiry.channel),
                ("name", Inquiry.name),
                ("company", Inquiry.company),
                ("email", Inquiry.email),
                ("phone", Inquiry.phone),
                ("status", Inquiry.status),
                ("assigned_architect", Assignee.name),
                ("id", Inquiry.id),
            ],
            joins=[(Assignee, Assignee.id == Inquiry.assigned_architect_id)],
            search=inquiry_service.search_filter,
            status_col=Inquiry.status,
            date_col=Inquiry.received_at,
            order=Inquiry.received_at.desc(),
            soft_delete=False,
        ),
        "proposals": ListSpec(
            Area.ARCHITECT_ASSIST,
            Proposal,
            [
                ("title", Proposal.title),
                ("opportunity", Opportunity.title),
                ("status", Proposal.status),
                ("version", Proposal.current_version),
                ("sla_due_at", Proposal.sla_due_at),
                ("sent_at", Proposal.sent_at),
                ("sla_breached", Proposal.sla_breached),
                ("created_at", Proposal.created_at),
                ("id", Proposal.id),
            ],
            joins=[(Opportunity, Opportunity.id == Proposal.opportunity_id)],
            search=lambda q: Proposal.title.ilike(f"%{q}%"),
            status_col=Proposal.status,
            date_col=Proposal.created_at,
            order=Proposal.created_at.desc(),
            soft_delete=False,
        ),
        "product_leads": ListSpec(
            Area.PRODUCT_LANE,
            ProductLead,
            [
                ("product", Product.title),
                ("account", Account.name),
                ("contact", Contact.name),
                ("contact_email", Contact.email),
                ("fit_score", ProductLead.fit_score),
                ("status", ProductLead.status),
                ("demo_status", ProductLead.demo_status),
                ("source", ProductLead.source),
                ("created_at", ProductLead.created_at),
                ("id", ProductLead.id),
            ],
            joins=[
                (Product, Product.id == ProductLead.product_kb_id),
                (Account, Account.id == ProductLead.account_id),
                (Contact, Contact.id == ProductLead.contact_id),
            ],
            search=lambda q: Account.name.ilike(f"%{q}%"),
            status_col=ProductLead.status,
            date_col=ProductLead.created_at,
            order=ProductLead.created_at.desc(),
            soft_delete=False,
        ),
        "outreach_messages": ListSpec(
            Area.PRODUCT_LANE,
            OutreachMessage,
            [
                ("direction", OutreachMessage.direction),
                ("status", OutreachMessage.status),
                ("step_no", OutreachMessage.step_no),
                ("to_email", OutreachMessage.to_email),
                ("from_email", OutreachMessage.from_email),
                ("subject", OutreachMessage.subject),
                ("reply_category", OutreachMessage.reply_category),
                ("is_bounce", OutreachMessage.is_bounce),
                ("sent_at", OutreachMessage.sent_at),
                ("created_at", OutreachMessage.created_at),
                ("id", OutreachMessage.id),
            ],
            search=lambda q: OutreachMessage.subject.ilike(f"%{q}%"),
            status_col=OutreachMessage.status,
            date_col=OutreachMessage.created_at,
            order=OutreachMessage.created_at.desc(),
            soft_delete=False,
        ),
        "suppression": ListSpec(
            Area.PRODUCT_LANE,
            Suppression,
            [
                ("email", Suppression.email),
                ("domain", Suppression.domain),
                ("reason", Suppression.reason),
                ("note", Suppression.note),
                ("added_at", Suppression.added_at),
            ],
            search=lambda q: func.coalesce(Suppression.email, Suppression.domain).ilike(f"%{q}%"),
            status_col=Suppression.reason,
            date_col=Suppression.added_at,
            order=Suppression.added_at.desc(),
            soft_delete=False,
        ),
        "content": ListSpec(
            Area.CONTENT,
            ContentItem,
            [
                ("title", ContentItem.title),
                ("type", ContentItem.type),
                ("status", ContentItem.status),
                ("source_type", ContentItem.source_type),
                ("planned_for", ContentItem.planned_for),
                ("published_at", ContentItem.published_at),
                ("published_url", ContentItem.published_url),
                ("owner", Owner.name),
                ("created_at", ContentItem.created_at),
                ("id", ContentItem.id),
            ],
            joins=[(Owner, Owner.id == ContentItem.owner_id)],
            search=lambda q: ContentItem.title.ilike(f"%{q}%"),
            status_col=ContentItem.status,
            date_col=ContentItem.created_at,
            order=ContentItem.created_at.desc(),
            soft_delete=False,
        ),
    }


# Chart data: name -> (overview section, key of the list inside it). Read with Analytics R.
CHARTS: dict[str, tuple[str, str]] = {
    "analytics_tenders_by_week": ("tenders", "by_week"),
    "analytics_tenders_by_stage": ("tenders", "by_stage"),
    "analytics_tenders_by_source": ("tenders", "by_source"),
    "analytics_pipeline_by_stage": ("pipeline", "by_stage"),
    "analytics_pipeline_by_source": ("pipeline", "by_source"),
    "analytics_regulatory_by_score": ("regulatory", "by_score"),
    "analytics_regulatory_by_regulator": ("regulatory", "by_regulator"),
    "analytics_outreach_by_category": ("outreach", "replies_by_category"),
}


def entities() -> list[str]:
    return sorted(_lists()) + sorted(CHARTS)


def area_for(entity: str) -> Area:
    if entity in CHARTS:
        return Area.ANALYTICS
    spec = _lists().get(entity)
    if spec is None:
        raise NotFound(f"Unknown export '{entity}'. Known: {', '.join(entities())}")
    return spec.area


def safe_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        return value.astimezone(PKT).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, int | float):
        return str(value)  # numbers (also negative ones) are data, not formulas
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


def _line(cells: list[Any]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerow([safe_cell(c) for c in cells])
    return buf.getvalue()


@dataclass(frozen=True)
class Filters:
    q: str | None = None
    status: list[str] | None = None
    created_from: date | None = None
    created_to: date | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            k: (v.isoformat() if isinstance(v, date) else v) for k, v in self.__dict__.items() if v
        }


def build_query(spec: ListSpec, f: Filters) -> Select[Any]:
    q = select(*[col.label(name) for name, col in spec.columns]).select_from(spec.model)
    for target, onclause in spec.joins:
        q = q.outerjoin(target, onclause)
    if spec.soft_delete:
        q = q.where(spec.model.deleted_at.is_(None))
    if f.q and spec.search is not None:
        q = q.where(spec.search(f.q))
    if f.status and spec.status_col is not None:
        q = q.where(spec.status_col.in_(f.status))
    if spec.date_col is not None and f.created_from:
        q = q.where(spec.date_col >= datetime.combine(f.created_from, time.min, PKT))
    if spec.date_col is not None and f.created_to:
        day_after = f.created_to + timedelta(days=1)
        q = q.where(spec.date_col < datetime.combine(day_after, time.min, PKT))
    if spec.order is not None:
        q = q.order_by(spec.order)
    return q


def _list_rows(db: Session, spec: ListSpec, f: Filters, counter: list[int]) -> Iterator[str]:
    yield "﻿" + _line([name for name, _ in spec.columns])  # BOM: Excel reads UTF-8 (Urdu)
    result = db.execute(build_query(spec, f).limit(MAX_ROWS + 1).execution_options(yield_per=1000))
    for row in result:
        if counter[0] >= MAX_ROWS:
            yield _line([f"Only the first {MAX_ROWS} rows were exported; narrow the filters."])
            break
        counter[0] += 1
        yield _line(list(row))


def _chart_rows(
    db: Session, entity: str, period: analytics_service.Period, counter: list[int]
) -> Iterator[str]:
    section, key = CHARTS[entity]
    data = getattr(analytics_service, section)(db, period)[key]
    rows: list[dict[str, Any]] = list(data)
    headers = list(rows[0].keys()) if rows else ["(no data)"]
    yield "﻿" + _line(headers)
    for row in rows:
        counter[0] += 1
        yield _line([row.get(h) for h in headers])


def export(
    db: Session,
    entity: str,
    user: User,
    filters: Filters,
    period: analytics_service.Period | None = None,
) -> Iterator[str]:
    """Return the CSV lines; the audit entry is written once the stream finishes."""
    counter = [0]
    if entity in CHARTS:
        rows = _chart_rows(db, entity, period or analytics_service.make_period(), counter)
    else:
        spec = _lists().get(entity)
        if spec is None:
            raise NotFound(f"Unknown export '{entity}'")
        if filters.status and spec.status_col is None:
            raise AppError("This list has no status filter", code="validation_error")
        rows = _list_rows(db, spec, filters, counter)

    def stream() -> Iterator[str]:
        yield from rows
        details = filters.as_dict()
        if period is not None and entity in CHARTS:
            details["period"] = period.as_dict()
        audit.record(
            db,
            "export",
            entity_type=entity,
            after={"rows": counter[0], "filters": details},
            user_id=user.id,
        )
        db.commit()

    return stream()


def filename(entity: str, now: datetime) -> str:
    return f"{entity}-{now.astimezone(PKT):%Y%m%d-%H%M}.csv"
