"""Opportunities (AM-05, AM-11) and tasks (AM-06)."""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Forbidden, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import (
    OPEN_STAGES,
    OPPORTUNITY_SOURCES,
    OPPORTUNITY_STAGES,
    TASK_PRIORITIES,
    TASK_STATUSES,
    Account,
    Contact,
    Opportunity,
    Signal,
    Task,
)
from app.models.core import User
from app.services import contact_service, notification_service, sector_service

# Default win probability per stage, used when the person does not give one.
STAGE_PROBABILITY = {
    "lead": 10,
    "discovery_call": 20,
    "nda_signed": 35,
    "proposal": 50,
    "negotiation": 75,
    "won": 100,
    "lost": 0,
}
OPP_FIELDS = (
    "title",
    "primary_contact_id",
    "value",
    "currency",
    "probability",
    "expected_close",
    "source",
    "products",
    "lost_reason",
    "owner_id",
    "confidential",
    "tags",
    "ref_type",
    "ref_id",
)


# ------------------------------------------------------------------ opportunities
def get_opportunity(db: Session, opp_id: uuid.UUID) -> Opportunity:
    opp = db.get(Opportunity, opp_id)
    if opp is None or opp.deleted_at is not None:
        raise NotFound("Opportunity not found")
    return opp


def _validate(db: Session, data: dict[str, Any], account_id: uuid.UUID | None) -> None:
    if data.get("source") and data["source"] not in OPPORTUNITY_SOURCES:
        raise AppError(f"Unknown source '{data['source']}'", code="validation_error")
    if data.get("currency") and data["currency"] not in ("PKR", "USD"):
        raise AppError("Currency must be PKR or USD", code="validation_error")
    if data.get("probability") is not None and not 0 <= int(data["probability"]) <= 100:
        raise AppError("Probability must be 0-100", code="validation_error")
    if data.get("primary_contact_id"):
        contact = db.get(Contact, data["primary_contact_id"])
        if contact is None or (account_id and contact.account_id not in (None, account_id)):
            raise AppError("The contact does not belong to this account", code="validation_error")


def create_opportunity(db: Session, data: dict[str, Any], user: User | None) -> Opportunity:
    """`user` is None for inquiries from the website form or e-mail (AA-01)."""
    account = db.get(Account, data["account_id"])
    if account is None or account.deleted_at is not None:
        raise AppError("Account not found", code="validation_error")
    _validate(db, data, account.id)
    stage = data.get("stage") or "lead"
    if stage not in OPPORTUNITY_STAGES:
        raise AppError(f"Unknown stage '{stage}'", code="validation_error")
    opp = Opportunity(account_id=account.id, stage=stage, created_by=user.id if user else None)
    for k in OPP_FIELDS:
        if data.get(k) is not None:
            setattr(opp, k, data[k])
    opp.owner_id = opp.owner_id or account.owner_id or (user.id if user else None)
    opp.confidential = opp.confidential or account.confidential
    if opp.probability is None:
        opp.probability = STAGE_PROBABILITY[stage]
    opp.position = _next_position(db, stage)
    db.add(opp)
    db.flush()
    slugs = data.get("sectors")
    if slugs is None:  # an opportunity inherits its account's sectors unless told otherwise
        slugs = sector_service.get_sectors(db, "account", account.id)
    sector_service.set_sectors(db, "opportunity", opp.id, slugs)
    db.commit()
    return opp


def _next_position(db: Session, stage: str) -> int:
    top = db.scalar(
        select(func.max(Opportunity.position)).where(
            Opportunity.stage == stage, Opportunity.deleted_at.is_(None)
        )
    )
    return (top or 0) + 1


def update_opportunity(db: Session, opp: Opportunity, changes: dict[str, Any]) -> Opportunity:
    _validate(db, changes, opp.account_id)
    for k in OPP_FIELDS:
        if k in changes:
            setattr(opp, k, changes[k])
    if changes.get("sectors") is not None:
        sector_service.set_sectors(db, "opportunity", opp.id, changes["sectors"])
    db.commit()
    return opp


def change_stage(
    db: Session,
    opp: Opportunity,
    stage: str,
    user: User,
    *,
    position: int | None = None,
    lost_reason: str | None = None,
) -> Opportunity:
    """Kanban drag and drop (AM-11) and stage changes (AM-05). Logged as a note on the
    account timeline so the history shows who moved it."""
    if stage not in OPPORTUNITY_STAGES:
        raise AppError(f"Unknown stage '{stage}'", code="validation_error")
    if stage == "lost" and not (lost_reason or opp.lost_reason):
        raise AppError("Give the reason the opportunity was lost", code="lost_reason_required")
    old = opp.stage
    opp.stage = stage
    if lost_reason:
        opp.lost_reason = lost_reason
    if old != stage:
        if opp.probability is None or opp.probability == STAGE_PROBABILITY.get(old):
            opp.probability = STAGE_PROBABILITY[stage]
        opp.closed_at = utcnow() if stage in ("won", "lost") else None
    opp.position = position if position is not None else _next_position(db, stage)
    if old != stage:
        contact_service.log_interaction(
            db,
            account_id=opp.account_id,
            type_="note",
            subject=f"Opportunity moved to {stage.replace('_', ' ')}: {opp.title}"[:500],
            body=f"{user.name} moved '{opp.title}' from {old.replace('_', ' ')} to "
            f"{stage.replace('_', ' ')}." + (f" Reason: {lost_reason}" if lost_reason else ""),
            user=user,
            commit=False,
        )
    db.commit()
    return opp


def delete_opportunity(db: Session, opp: Opportunity) -> None:
    opp.deleted_at = utcnow()
    db.commit()


def decorate_opportunities(db: Session, opps: list[Opportunity]) -> list[Opportunity]:
    ids = {o.account_id for o in opps}
    names = (
        dict(db.execute(select(Account.id, Account.name).where(Account.id.in_(ids))).all())
        if ids
        else {}
    )
    sector_service.attach(db, "opportunity", opps)
    for o in opps:
        o.account_name = names.get(o.account_id)  # type: ignore[attr-defined]
    return opps


def pipeline_totals(opps: list[Opportunity]) -> dict[str, dict[str, Any]]:
    """Value per stage and currency, plus the probability-weighted value (Pipeline screen)."""
    out: dict[str, dict[str, Any]] = {
        s: {
            "count": 0,
            "PKR": Decimal(0),
            "USD": Decimal(0),
            "weighted_PKR": Decimal(0),
            "weighted_USD": Decimal(0),
        }
        for s in OPPORTUNITY_STAGES
    }
    for o in opps:
        row = out[o.stage]
        row["count"] += 1
        if o.value is not None:
            row[o.currency] += o.value
            row[f"weighted_{o.currency}"] += o.value * Decimal(o.probability or 0) / 100
    return out


def search_filter(q: str) -> Any:
    like = f"%{q}%"
    return or_(Opportunity.title.ilike(like))


# ------------------------------------------------------------------ tasks (AM-06)
TASK_ENTITIES = ("account", "contact", "opportunity", "tender", "regulatory_item", "signal")


def get_task(db: Session, task_id: uuid.UUID) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise NotFound("Task not found")
    return task


def _validate_task(data: dict[str, Any]) -> None:
    if data.get("priority") and data["priority"] not in TASK_PRIORITIES:
        raise AppError("Priority must be low, normal or high", code="validation_error")
    if data.get("status") and data["status"] not in TASK_STATUSES:
        raise AppError("Status must be open, done or cancelled", code="validation_error")
    if data.get("entity_type") and data["entity_type"] not in TASK_ENTITIES:
        raise AppError("Unknown linked record type", code="validation_error")
    if bool(data.get("entity_type")) != bool(data.get("entity_id")) and (
        "entity_type" in data or "entity_id" in data
    ):
        raise AppError("Give both the linked record type and id", code="validation_error")


def create_task(
    db: Session, data: dict[str, Any], user: User | None, *, commit: bool = True
) -> Task:
    _validate_task(data)
    task = Task(
        title=data["title"][:300],
        description=data.get("description"),
        due_at=data.get("due_at"),
        priority=data.get("priority") or "normal",
        assignee_id=data.get("assignee_id") or (user.id if user else None),
        entity_type=data.get("entity_type"),
        entity_id=data.get("entity_id"),
        created_by=user.id if user else None,
    )
    db.add(task)
    if commit:
        db.commit()
    if task.assignee_id and user is not None and task.assignee_id != user.id and commit:
        assignee = db.get(User, task.assignee_id)
        if assignee is not None:
            notification_service.notify(
                db,
                assignee,
                event_type="task_assigned",
                title=f"New task: {task.title[:200]}",
                body=f"Assigned by {user.name}."
                + (f" Due {task.due_at:%d %b %Y}." if task.due_at else ""),
                link="/tasks",
                dedupe_key=f"task_assigned:{task.id}",
            )
    return task


def can_edit_task(user: User, task: Task) -> bool:
    """Account Map writers edit any task; anyone edits a task assigned to them (D-87)."""
    return task.assignee_id == user.id or has_permission(user.roles, Area.ACCOUNTS, Level.W)


def update_task(db: Session, task: Task, changes: dict[str, Any], user: User) -> Task:
    if not can_edit_task(user, task):
        raise Forbidden("You can only update tasks assigned to you")
    _validate_task(changes)
    for k in ("title", "description", "due_at", "priority", "assignee_id", "status"):
        if k in changes:
            setattr(task, k, changes[k])
    if "status" in changes:
        task.completed_at = utcnow() if task.status == "done" else None
    db.commit()
    return task


def overdue_filter(now: datetime | None = None) -> Any:
    now = now or utcnow()
    return (Task.status == "open") & (Task.due_at.is_not(None)) & (Task.due_at < now)


def notify_overdue(db: Session, now: datetime | None = None) -> tuple[int, int]:
    """AM-06: one notification per overdue task and due date (idempotent, NFR-07)."""
    now = now or utcnow()
    tasks = list(
        db.scalars(
            select(Task)
            .where(overdue_filter(now), Task.assignee_id.is_not(None))
            .where(Task.due_at > now - timedelta(days=30))
            .order_by(Task.due_at)
            .limit(500)
        )
    )
    sent = 0
    for task in tasks:
        user = db.get(User, task.assignee_id) if task.assignee_id else None
        if user is None or not user.is_active:
            continue
        assert task.due_at is not None
        sent += len(
            notification_service.notify(
                db,
                user,
                event_type="task_overdue",
                title=f"Overdue task: {task.title[:200]}",
                body=f"It was due {task.due_at:%d %b %Y %H:%M} UTC.",
                link="/tasks",
                dedupe_key=f"task_overdue:{task.id}:{task.due_at.isoformat()}",
            )
        )
    return len(tasks), sent


def linked_labels(db: Session, tasks: list[Task]) -> list[Task]:
    """A readable label and link for each task's linked record."""
    from app.models.regulatory import RegulatoryItem
    from app.models.tenders import Tender

    models: dict[str, Any] = {
        "account": (Account, "name", "/accounts/{}"),
        "contact": (Contact, "name", "/contacts?id={}"),
        "opportunity": (Opportunity, "title", "/pipeline?id={}"),
        "tender": (Tender, "title", "/tenders/{}"),
        "regulatory_item": (RegulatoryItem, "title", "/regulatory/{}"),
        "signal": (Signal, "title", "/signals?id={}"),
    }
    by_type: dict[str, set[uuid.UUID]] = {}
    for t in tasks:
        if t.entity_type and t.entity_id:
            by_type.setdefault(t.entity_type, set()).add(t.entity_id)
    labels: dict[tuple[str, uuid.UUID], str] = {}
    for entity_type, ids in by_type.items():
        model, attr, _ = models[entity_type]
        for row_id, label in db.execute(
            select(model.id, getattr(model, attr)).where(model.id.in_(ids))
        ):
            labels[(entity_type, row_id)] = label
    now = utcnow()
    for t in tasks:
        key = (t.entity_type, t.entity_id) if t.entity_type and t.entity_id else None
        t.entity_label = labels.get(key) if key else None  # type: ignore[attr-defined]
        t.entity_link = (  # type: ignore[attr-defined]
            models[str(t.entity_type)][2].format(t.entity_id) if key else None
        )
        t.overdue = bool(t.status == "open" and t.due_at and t.due_at < now)  # type: ignore[attr-defined]
    return tasks


__all__ = ["OPEN_STAGES"]


def advance_stage(db: Session, opp: Opportunity, stage: str, user: User) -> bool:
    """Move an open opportunity forward to `stage` when an Architect Assist step happens
    (discovery call held, NDA signed, proposal sent). Never moves it back, never reopens a
    won or lost deal. Returns True if the stage changed."""
    if opp.stage not in OPEN_STAGES or stage not in OPEN_STAGES:
        return False
    if OPEN_STAGES.index(stage) <= OPEN_STAGES.index(opp.stage):
        return False
    change_stage(db, opp, stage, user)
    return True
