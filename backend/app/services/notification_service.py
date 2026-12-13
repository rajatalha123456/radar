"""Notification centre (CORE-04): in-app notifications plus per-user external channels.

Each user picks channels per event type in `users.notification_prefs["events"]`. External
deliveries are queued as Celery tasks; a `dedupe_key` makes every alert idempotent (NFR-07).
"""

import uuid
from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.models.core import Notification, User
from app.notifications.channels import Channel, ChannelError, default_channels
from app.services import settings_service

# Event types and their default channels. New modules add their events here.
EVENT_TYPES: dict[str, list[str]] = {
    "test": ["in_app", "email", "telegram"],
    "kb_doc_expiry": ["in_app", "email"],
    "job_failed": ["in_app", "email"],
    "ai_quota": ["in_app", "email"],
    "tender_alert": ["in_app", "email", "telegram"],
    "tender_digest": ["in_app", "email"],
    "tender_deadline": ["in_app", "email", "telegram"],
    "tender_corrigendum": ["in_app", "email", "telegram"],
    "tender_decision": ["in_app", "email"],
    "source_health": ["in_app", "email"],
    "task_assigned": ["in_app", "email"],
    "task_overdue": ["in_app", "email"],
    "regulatory_alert": ["in_app", "email", "telegram"],
    "signal_alert": ["in_app", "email", "telegram"],
    "inquiry_assigned": ["in_app", "email", "telegram"],
    "brief_ready": ["in_app"],
    "proposal_review": ["in_app", "email"],
    "proposal_decision": ["in_app", "email"],
    "proposal_sla": ["in_app", "email", "telegram"],
    "mailbox_error": ["in_app", "email"],
    "sequence_review": ["in_app", "email"],
    "outreach_interested": ["in_app", "email", "telegram"],
    "outreach_reply": ["in_app"],
    "content_review": ["in_app"],
    "weekly_digest": ["in_app", "email"],
}
CHANNELS = ("in_app", "email", "telegram", "slack", "whatsapp")


def _enqueue_default(notification_id: uuid.UUID) -> None:
    from app.workers.tasks import deliver_notification

    deliver_notification.delay(str(notification_id))


# Replaced in tests so deliveries run inline.
enqueue: Callable[[uuid.UUID], None] = _enqueue_default
channel_registry: Callable[[], dict[str, Channel]] = default_channels


def channels_for(db: Session, user: User, event_type: str) -> list[str]:
    prefs: dict[str, Any] = (user.notification_prefs or {}).get("events", {})
    chosen = prefs.get(event_type, EVENT_TYPES.get(event_type, ["in_app"]))
    enabled = settings_service.get(db, "notification_channels")
    # Skip channels the server is not set up for (no SMTP_HOST, no bot token, ...): queueing
    # them would only fail and retry, and keep the worker from real work.
    registry = channel_registry()
    return [
        c
        for c in chosen
        if c == "in_app"
        or (enabled.get(c, False) and c in registry and registry[c].is_configured())
    ]


def notify(
    db: Session,
    user: User,
    *,
    event_type: str,
    title: str,
    body: str = "",
    link: str | None = None,
    dedupe_key: str | None = None,
    channels: list[str] | None = None,
) -> list[Notification]:
    created: list[Notification] = []
    for channel in channels or channels_for(db, user, event_type):
        key = f"{dedupe_key}:{user.id}:{channel}" if dedupe_key else None
        if key and db.scalar(select(Notification.id).where(Notification.dedupe_key == key)):
            continue
        n = Notification(
            user_id=user.id,
            type=event_type,
            title=title[:300],
            body=body,
            link=link,
            channel=channel,
            dedupe_key=key,
        )
        if channel == "in_app":
            n.status = "sent"
            n.sent_at = utcnow()
        db.add(n)
        created.append(n)
    db.commit()
    for n in created:
        if n.channel != "in_app":
            enqueue(n.id)
    return created


def notify_many(db: Session, users: Iterable[User], **kwargs: Any) -> int:
    """Notify each distinct active user once; returns the number of notifications created."""
    seen: set[uuid.UUID] = set()
    count = 0
    for user in users:
        if user.id in seen or not user.is_active:
            continue
        seen.add(user.id)
        count += len(notify(db, user, **kwargs))
    return count


def users_with_roles(db: Session, *roles: str) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .where(User.is_active.is_(True), User.roles.overlap(list(roles)))
            .order_by(User.email)
        )
    )


def notify_admins(db: Session, **kwargs: Any) -> None:
    admins = db.scalars(
        select(User).where(User.roles.contains(["admin"]), User.is_active.is_(True))
    )
    for admin in admins:
        notify(db, admin, **kwargs)


def deliver(db: Session, notification_id: uuid.UUID) -> Notification:
    """Send one queued external notification. Safe to call twice: sent ones are skipped."""
    n = db.get(Notification, notification_id)
    if n is None:
        raise LookupError(f"Notification {notification_id} not found")
    if n.status == "sent":
        return n
    user = db.get(User, n.user_id)
    channel = channel_registry().get(n.channel)
    try:
        if user is None or channel is None:
            raise ChannelError(f"Unknown channel or user for notification {n.id}")
        channel.send(user, n)
        n.status, n.sent_at, n.error = "sent", utcnow(), None
    except ChannelError as exc:
        n.status, n.error = "failed", str(exc)[:1000]
    db.commit()
    return n
