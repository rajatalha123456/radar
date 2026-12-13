"""Audit log viewer (CORE-05). Admin and Director read only."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.permissions import Area, Level
from app.models.core import AuditLog, User
from app.schemas.common import Page
from app.schemas.system import AuditOut

router = APIRouter(prefix="/audit", tags=["audit"])

Reader = Annotated[User, Depends(require(Area.AUDIT, Level.R))]


@router.get("", response_model=Page[AuditOut])
def list_audit(
    _: Reader,
    db: DB,
    paging: Paging,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
) -> Page[AuditOut]:
    q = select(AuditLog)
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if user_id:
        q = q.where(AuditLog.user_id == user_id)
    if action:
        q = q.where(AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(
        q.order_by(AuditLog.at.desc()).offset(paging.offset).limit(paging.page_size)
    ).all()
    return Page(
        items=[AuditOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )
