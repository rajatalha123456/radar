"""Opportunities (AM-05, AM-11) and tasks (AM-06).

Opportunities: read Accounts R, write Accounts W. Tasks: anyone logged in sees and edits the
tasks assigned to them; Accounts W edits any task (D-87).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select

from app.api.deps import DB, CurrentUser, Paging, require
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Opportunity, Task
from app.models.core import User
from app.schemas.accounts import (
    OpportunityCreate,
    OpportunityOut,
    OpportunityUpdate,
    PipelineOut,
    StageChange,
    StageTotal,
    TaskCreate,
    TaskOut,
    TaskUpdate,
)
from app.schemas.common import Page
from app.services import pipeline_service, sector_service

router = APIRouter(tags=["pipeline"])

Reader = Annotated[User, Depends(require(Area.ACCOUNTS, Level.R))]
Writer = Annotated[User, Depends(require(Area.ACCOUNTS, Level.W))]


def _out(db: DB, opp: Opportunity) -> OpportunityOut:
    pipeline_service.decorate_opportunities(db, [opp])
    return OpportunityOut.model_validate(opp)


def _filtered(
    stage: str | None,
    owner_id: uuid.UUID | None,
    sector: str | None,
    source: str | None,
    account_id: uuid.UUID | None,
    q: str | None,
):
    query = select(Opportunity).where(Opportunity.deleted_at.is_(None))
    if stage:
        query = query.where(Opportunity.stage == stage)
    if owner_id:
        query = query.where(Opportunity.owner_id == owner_id)
    if sector:
        query = query.where(sector_service.has_sector("opportunity", Opportunity.id, sector))
    if source:
        query = query.where(Opportunity.source == source)
    if account_id:
        query = query.where(Opportunity.account_id == account_id)
    if q:
        query = query.where(pipeline_service.search_filter(q))
    return query


@router.get("/opportunities", response_model=PipelineOut)
def list_opportunities(
    _: Reader,
    db: DB,
    stage: str | None = None,
    owner_id: uuid.UUID | None = None,
    sector: str | None = None,
    source: str | None = None,
    account_id: uuid.UUID | None = None,
    q: str | None = None,
) -> PipelineOut:
    """Kanban and list views (AM-11): every matching opportunity plus value totals per stage."""
    query = _filtered(stage, owner_id, sector, source, account_id, q)
    rows = list(
        db.scalars(query.order_by(Opportunity.position, Opportunity.created_at).limit(1000))
    )
    pipeline_service.decorate_opportunities(db, rows)
    totals = pipeline_service.pipeline_totals(rows)
    return PipelineOut(
        items=[OpportunityOut.model_validate(o) for o in rows],
        totals={k: StageTotal(**v) for k, v in totals.items()},
    )


@router.post("/opportunities", response_model=OpportunityOut, status_code=201)
def create_opportunity(body: OpportunityCreate, user: Writer, db: DB) -> OpportunityOut:
    return _out(db, pipeline_service.create_opportunity(db, body.model_dump(), user))


@router.get("/opportunities/{opp_id}", response_model=OpportunityOut)
def get_opportunity(opp_id: uuid.UUID, _: Reader, db: DB) -> OpportunityOut:
    return _out(db, pipeline_service.get_opportunity(db, opp_id))


@router.patch("/opportunities/{opp_id}", response_model=OpportunityOut)
def update_opportunity(
    opp_id: uuid.UUID, body: OpportunityUpdate, _: Writer, db: DB
) -> OpportunityOut:
    opp = pipeline_service.get_opportunity(db, opp_id)
    changes = body.model_dump(exclude_unset=True)
    return _out(db, pipeline_service.update_opportunity(db, opp, changes))


@router.post("/opportunities/{opp_id}/stage", response_model=OpportunityOut)
def change_stage(opp_id: uuid.UUID, body: StageChange, user: Writer, db: DB) -> OpportunityOut:
    opp = pipeline_service.get_opportunity(db, opp_id)
    return _out(
        db,
        pipeline_service.change_stage(
            db, opp, body.stage, user, position=body.position, lost_reason=body.lost_reason
        ),
    )


@router.delete("/opportunities/{opp_id}", status_code=204)
def delete_opportunity(opp_id: uuid.UUID, _: Writer, db: DB) -> None:
    pipeline_service.delete_opportunity(db, pipeline_service.get_opportunity(db, opp_id))


# ------------------------------------------------------------------ tasks
@router.get("/tasks", response_model=Page[TaskOut])
def list_tasks(
    user: CurrentUser,
    db: DB,
    paging: Paging,
    mine: bool = False,
    status: str | None = "open",
    assignee_id: uuid.UUID | None = None,
    overdue: bool = False,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
) -> Page[TaskOut]:
    q = select(Task)
    if not has_permission(user.roles, Area.ACCOUNTS, Level.R) or mine:
        q = q.where(Task.assignee_id == user.id)
    elif assignee_id:
        q = q.where(Task.assignee_id == assignee_id)
    if status:
        q = q.where(Task.status == status)
    if overdue:
        q = q.where(pipeline_service.overdue_filter())
    if entity_type:
        q = q.where(Task.entity_type == entity_type)
    if entity_id:
        q = q.where(Task.entity_id == entity_id)
    if paging.q:
        q = q.where(or_(Task.title.ilike(f"%{paging.q}%"), Task.description.ilike(f"%{paging.q}%")))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(
        db.scalars(
            q.order_by(Task.due_at.asc().nulls_last(), Task.created_at.desc())
            .offset(paging.offset)
            .limit(paging.page_size)
        )
    )
    pipeline_service.linked_labels(db, rows)
    return Page(
        items=[TaskOut.model_validate(t) for t in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(body: TaskCreate, user: Writer, db: DB) -> TaskOut:
    task = pipeline_service.create_task(db, body.model_dump(), user)
    return TaskOut.model_validate(pipeline_service.linked_labels(db, [task])[0])


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: uuid.UUID, body: TaskUpdate, user: CurrentUser, db: DB) -> TaskOut:
    task = pipeline_service.get_task(db, task_id)
    task = pipeline_service.update_task(db, task, body.model_dump(exclude_unset=True), user)
    return TaskOut.model_validate(pipeline_service.linked_labels(db, [task])[0])
