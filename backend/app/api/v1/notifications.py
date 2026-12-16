"""Notification centre API (CORE-04)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, update

from app.api.deps import DB, CurrentUser, Paging, require
from app.core.db import utcnow
from app.core.errors import NotFound
from app.core.permissions import Area, Level
from app.models.core import Notification, User
from app.schemas.common import Page
from app.schemas.system import NotificationOut, TestAlertResult, TestNotificationIn
from app.services import notification_service

router = APIRouter(prefix="/notifications", tags=["notifications"])

AdminWriter = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]


@router.get("", response_model=Page[NotificationOut])
def list_mine(
    user: CurrentUser, db: DB, paging: Paging, unread: bool = False, channel: str | None = "in_app"
) -> Page[NotificationOut]:
    q = select(Notification).where(Notification.user_id == user.id)
    if channel:
        q = q.where(Notification.channel == channel)
    if unread:
        q = q.where(Notification.read_at.is_(None))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(
        q.order_by(Notification.created_at.desc()).offset(paging.offset).limit(paging.page_size)
    ).all()
    return Page(
        items=[NotificationOut.model_validate(n) for n in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/unread-count")
def unread_count(user: CurrentUser, db: DB) -> dict[str, int]:
    count = (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user.id,
                Notification.channel == "in_app",
                Notification.read_at.is_(None),
            )
        )
        or 0
    )
    return {"count": count}


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: uuid.UUID, user: CurrentUser, db: DB) -> NotificationOut:
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise NotFound("Notification not found")
    if n.read_at is None:
        n.read_at = utcnow()
        db.commit()
    return NotificationOut.model_validate(n)


@router.post("/read-all", status_code=204)
def mark_all_read(user: CurrentUser, db: DB) -> None:
    db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    db.commit()


@router.post("/test-me", response_model=list[TestAlertResult])
def send_test_to_me(user: CurrentUser, db: DB) -> list[TestAlertResult]:
    """ENG-06: "Send test alert". Sent now on in-app, e-mail and Telegram; each channel says
    whether it worked, so a user finds a wrong chat id or a mail problem in one click."""
    return [TestAlertResult(**r) for r in notification_service.send_test_alert(db, user)]


@router.post("/test", response_model=list[NotificationOut], status_code=201)
def send_test(body: TestNotificationIn, _: AdminWriter, db: DB) -> list[NotificationOut]:
    """Admin sends a test notification to a user on chosen channels (Phase 0 acceptance)."""
    target = db.get(User, body.user_id)
    if target is None:
        raise NotFound("User not found")
    created = notification_service.notify(
        db,
        target,
        event_type="test",
        title="Test notification from Novu Deal Radar",
        body="If you can read this, this channel works.",
        link="/notifications",
        channels=body.channels,
    )
    for n in created:
        db.refresh(n)
    return [NotificationOut.model_validate(n) for n in created]
