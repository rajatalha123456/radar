"""Regulatory Watch records (RW-02, RW-04..RW-07).

- RW-02: one row per notice (deduplicated by source + URL), its document stored with text.
- RW-04: link to every account whose type is among the affected account types, with a
  `regulatory` signal on each account.
- RW-05: items scoring at or above `thresholds.regulatory_task_score` (default 60) create a task
  for each linked account's owner; advisory and LinkedIn drafts wait for human review.
- RW-06: calendar of compliance deadlines.
- RW-07: a source carries sectors and account types; its items inherit them.
"""

import hashlib
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, NotFound
from app.models.accounts import Account, Task
from app.models.core import Source, User
from app.models.regulatory import REG_STATUSES, RegulatoryImpact, RegulatoryItem
from app.models.sectors import AccountType
from app.services import (
    account_service,
    notification_service,
    pipeline_service,
    sector_service,
    settings_service,
)

EDITABLE = (
    "title",
    "ref_no",
    "regulator",
    "summary",
    "published_at",
    "status",
    "advisory_draft",
    "linkedin_draft",
    "deadlines",
    "opportunity_score",
    "affected_entity_types",
)
# Fields that, when a person changes an AI value, count as a correction (Section 7, rule 11).
AI_EDITABLE = ("summary", "deadlines", "opportunity_score", "affected_entity_types")


def _enqueue_ai_default(item_id: uuid.UUID) -> None:
    from app.workers.tasks import process_regulatory_item

    process_regulatory_item.apply_async(args=[str(item_id)], queue="ai")


# Replaced in tests so the AI step runs inline.
enqueue_ai: Callable[[uuid.UUID], None] = _enqueue_ai_default


def dedupe_hash(source_key: str, url: str | None, ref_no: str | None, title: str) -> str:
    basis = url or f"{ref_no or ''}|{title.strip().lower()}"
    return hashlib.sha256(f"{source_key}|{basis}".encode()).hexdigest()


def find_by_hash(db: Session, value: str) -> RegulatoryItem | None:
    return db.scalar(select(RegulatoryItem).where(RegulatoryItem.dedupe_hash == value))


def get_item(db: Session, item_id: uuid.UUID) -> RegulatoryItem:
    item = db.get(RegulatoryItem, item_id)
    if item is None or item.deleted_at is not None:
        raise NotFound("Regulatory item not found")
    return item


def create_item(
    db: Session,
    *,
    fields: dict[str, Any],
    raw_text: str,
    source: Source | None,
    hash_value: str,
    origin: str,
) -> RegulatoryItem:
    item = RegulatoryItem(
        source_id=source.id if source else None,
        regulator=(fields.get("regulator") or (source.name if source else "Unknown"))[:60],
        ref_no=(fields.get("ref_no") or None),
        title=(fields.get("title") or "Untitled notice")[:1000],
        url=fields.get("url"),
        published_at=fields.get("published_at"),
        raw_text=raw_text,
        dedupe_hash=hash_value,
        origin=origin,
    )
    db.add(item)
    db.flush()
    if source is not None:
        # RW-07: the source's sectors apply to its items; marked "source" so people can correct.
        inherited = sector_service.get_sectors(db, "source", source.id)
        sector_service.add_sectors(db, "regulatory_item", item.id, inherited, "source")
    tag_keywords(db, item)
    return item


def tag_keywords(db: Session, item: RegulatoryItem) -> list[str]:
    """Free keyword tagger over the title (SEC-01 keywords); never replaces people's tags."""
    found = sector_service.match_sectors(db, f"{item.title}\n{item.regulator}")
    return sector_service.add_sectors(db, "regulatory_item", item.id, found, "keyword")


def source_account_types(db: Session, item: RegulatoryItem) -> list[str]:
    source = db.get(Source, item.source_id) if item.source_id else None
    return list(source.account_type_slugs or []) if source else []


def valid_account_types(db: Session, slugs: list[str]) -> list[str]:
    """Only slugs that exist in the managed list (RW-09); unknown AI guesses are dropped."""
    known = {t.slug for t in sector_service.list_account_types(db)}
    return [s for s in dict.fromkeys(s.strip().lower() for s in slugs if s) if s in known]


# ------------------------------------------------------------------ RW-04 account links
def affected_accounts(db: Session, item: RegulatoryItem) -> list[Account]:
    slugs = item.affected_entity_types or []
    if not slugs:
        return []
    return list(
        db.scalars(
            select(Account)
            .join(AccountType, AccountType.id == Account.account_type_id)
            .where(
                AccountType.slug.in_(slugs),
                Account.deleted_at.is_(None),
                Account.merged_into_id.is_(None),
            )
            .order_by(Account.name)
        )
    )


def link_accounts(db: Session, item: RegulatoryItem) -> int:
    """RW-04: impact row and `regulatory` signal per affected account. Idempotent."""
    have = set(
        db.scalars(
            select(RegulatoryImpact.account_id).where(
                RegulatoryImpact.regulatory_item_id == item.id
            )
        )
    )
    summary = f"{item.regulator}: {item.title}"
    if item.summary:
        summary += f" — {item.summary[:400]}"
    new = 0
    for account in affected_accounts(db, item):
        if account.id not in have:
            db.add(RegulatoryImpact(regulatory_item_id=item.id, account_id=account.id))
            new += 1
        account_service.add_signal(
            db,
            account,
            signal_type="regulatory",
            ref_type="regulatory_item",
            ref_id=item.id,
            summary=summary,
            score=item.opportunity_score,
        )
    item.linked_at = utcnow()
    db.commit()
    return new


def impacts(db: Session, item: RegulatoryItem) -> list[dict[str, Any]]:
    rows = db.execute(
        select(RegulatoryImpact, Account.name, Account.owner_id, Task.status)
        .join(Account, Account.id == RegulatoryImpact.account_id)
        .outerjoin(Task, Task.id == RegulatoryImpact.task_id)
        .where(RegulatoryImpact.regulatory_item_id == item.id)
        .order_by(Account.name)
    )
    return [
        {
            "account_id": imp.account_id,
            "account_name": name,
            "owner_id": owner_id,
            "task_id": imp.task_id,
            "task_status": status,
            "matched_by": imp.matched_by,
        }
        for imp, name, owner_id, status in rows
    ]


def add_impact(db: Session, item: RegulatoryItem, account: Account) -> None:
    exists = db.scalar(
        select(RegulatoryImpact.id).where(
            RegulatoryImpact.regulatory_item_id == item.id,
            RegulatoryImpact.account_id == account.id,
        )
    )
    if not exists:
        db.add(
            RegulatoryImpact(regulatory_item_id=item.id, account_id=account.id, matched_by="manual")
        )
    account_service.add_signal(
        db,
        account,
        signal_type="regulatory",
        ref_type="regulatory_item",
        ref_id=item.id,
        summary=f"{item.regulator}: {item.title}",
        score=item.opportunity_score,
    )
    db.commit()


# ------------------------------------------------------------------ RW-05 tasks and alerts
def task_threshold(db: Session) -> int:
    return int(settings_service.get(db, "thresholds").get("regulatory_task_score", 60))


def create_tasks(db: Session, item: RegulatoryItem) -> int:
    """RW-05: a task per linked account for its owner (or the sector owners when the account
    has none). Runs once per item; links the task to the impact row."""
    if item.opportunity_score is None or item.opportunity_score < task_threshold(db):
        return 0
    rows = list(
        db.execute(
            select(RegulatoryImpact, Account)
            .join(Account, Account.id == RegulatoryImpact.account_id)
            .where(
                RegulatoryImpact.regulatory_item_id == item.id, RegulatoryImpact.task_id.is_(None)
            )
        )
    )
    fallback = recipients(db, item)
    # Due a week from now, or a week before the first deadline if that is sooner (not past).
    now = utcnow()
    due_at = now + timedelta(days=7)
    deadline = _first_deadline(item)
    if deadline is not None:
        before = datetime.combine(deadline, datetime.min.time(), tzinfo=now.tzinfo) - timedelta(
            days=7
        )
        due_at = max(min(due_at, before), now + timedelta(days=1))
    created_tasks: list[Task] = []
    for impact, account in rows:
        assignee = account.owner_id or (fallback[0].id if fallback else None)
        task = pipeline_service.create_task(
            db,
            {
                "title": f"Regulatory follow-up for {account.name}: {item.title}"[:300],
                "description": (
                    f"{item.regulator} {item.ref_no or ''}\n{item.summary or ''}\n\n"
                    "Review the advisory draft on the regulatory item before contacting the "
                    "client."
                ).strip(),
                "due_at": due_at,
                "priority": "high" if item.opportunity_score >= 80 else "normal",
                "assignee_id": assignee,
                "entity_type": "regulatory_item",
                "entity_id": item.id,
            },
            None,
            commit=False,
        )
        db.flush()
        impact.task_id = task.id
        created_tasks.append(task)
    item.tasks_created_at = utcnow()
    db.commit()
    for task in created_tasks:
        person = db.get(User, task.assignee_id) if task.assignee_id else None
        if person is not None and person.is_active:
            notification_service.notify(
                db,
                person,
                event_type="task_assigned",
                title=f"New task: {task.title[:200]}",
                body="Created by Regulatory Watch (RW-05).",
                link="/tasks",
                dedupe_key=f"task_assigned:{task.id}",
            )
    return len(created_tasks)


def _first_deadline(item: RegulatoryItem) -> date | None:
    days = []
    for d in item.deadlines or []:
        try:
            days.append(date.fromisoformat(str(d.get("date"))[:10]))
        except ValueError:
            continue
    future = [d for d in days if d >= date.today()]
    return min(future) if future else None


def recipients(db: Session, item: RegulatoryItem) -> list[User]:
    return sector_service.recipients(db, sector_service.get_sectors(db, "regulatory_item", item.id))


def alert(db: Session, item: RegulatoryItem) -> int:
    """Notify sector owners (SEC-02) when an item reaches the task threshold."""
    if item.opportunity_score is None or item.opportunity_score < task_threshold(db):
        return 0
    return notification_service.notify_many(
        db,
        recipients(db, item),
        event_type="regulatory_alert",
        title=f"{item.regulator} notice scored {item.opportunity_score}: {item.title[:180]}",
        body=(item.summary or "")[:500],
        link=f"/regulatory/{item.id}",
        dedupe_key=f"regulatory_alert:{item.id}",
    )


def after_ai(db: Session, item: RegulatoryItem) -> None:
    link_accounts(db, item)
    if item.tasks_created_at is None:
        create_tasks(db, item)
    alert(db, item)


# ------------------------------------------------------------------ edits
def update_item(
    db: Session, item: RegulatoryItem, changes: dict[str, Any], user: User
) -> RegulatoryItem:
    if "status" in changes and changes["status"] not in REG_STATUSES:
        raise AppError("Unknown status", code="validation_error")
    if "sectors" in changes:
        slugs = changes.pop("sectors")
        if slugs is not None:
            sector_service.set_sectors(db, "regulatory_item", item.id, slugs)
    if "affected_entity_types" in changes and changes["affected_entity_types"] is not None:
        wanted = changes["affected_entity_types"]
        valid = valid_account_types(db, wanted)
        if len(valid) != len(set(wanted)):
            raise AppError("Unknown account type", code="validation_error")
        changes["affected_entity_types"] = valid
    corrected = set(item.corrected_fields or [])
    for key in EDITABLE:
        if key not in changes:
            continue
        if (
            key in AI_EDITABLE
            and key in (item.ai_fields or [])
            and getattr(item, key) != changes[key]
        ):
            corrected.add(key)
        setattr(item, key, changes[key])
    item.corrected_fields = sorted(corrected)
    db.commit()
    if "affected_entity_types" in changes:
        link_accounts(db, item)
    return item


def search_filter(q: str) -> Any:
    like = f"%{q}%"
    return or_(
        RegulatoryItem.title.ilike(like),
        RegulatoryItem.ref_no.ilike(like),
        RegulatoryItem.summary.ilike(like),
        RegulatoryItem.regulator.ilike(like),
    )


def calendar(db: Session, start: date, end: date) -> list[dict[str, Any]]:
    """RW-06: every extracted deadline between two dates, earliest first."""
    items = db.scalars(
        select(RegulatoryItem).where(
            RegulatoryItem.deleted_at.is_(None),
            RegulatoryItem.status != "dismissed",
            RegulatoryItem.deadlines != [],
        )
    )
    out = []
    for item in items:
        for d in item.deadlines or []:
            try:
                day = date.fromisoformat(str(d.get("date"))[:10])
            except ValueError:
                continue
            if start <= day <= end:
                out.append(
                    {
                        "date": day,
                        "description": d.get("description") or "",
                        "item_id": item.id,
                        "regulator": item.regulator,
                        "title": item.title,
                        "opportunity_score": item.opportunity_score,
                    }
                )
    return sorted(out, key=lambda r: (r["date"], r["regulator"]))
