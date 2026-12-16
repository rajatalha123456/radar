"""Alert e-mail checks for Admin -> Mailboxes (ENG-02): what SMTP is set up, how much of the
hourly limit is used, the last failure, and a test send that reports errors plainly."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.core import Notification, User
from app.notifications import channels
from app.services import notification_service, settings_service


def smtp_status(db: Session) -> dict[str, Any]:
    s = get_settings()
    last = db.scalars(
        select(Notification)
        .where(Notification.channel == "email", Notification.status == "failed")
        .order_by(Notification.updated_at.desc())
        .limit(1)
    ).first()
    waiting = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.channel == "email", Notification.status == "deferred"
        )
    )
    return {
        "configured": bool(s.smtp_host),
        "host": s.smtp_host,
        "port": s.smtp_port,
        "security": "ssl" if s.smtp_ssl else ("starttls" if s.smtp_starttls else "none"),
        "sender": s.smtp_from,
        "username_set": bool(s.smtp_username),
        "password_set": bool(s.smtp_password),
        "alerts_per_hour": int(settings_service.get(db, "mail").get("alerts_per_hour") or 0),
        "sent_last_hour": notification_service.emails_last_hour(db),
        "waiting": int(waiting or 0),
        "last_failure": {"at": last.updated_at, "error": last.error or ""} if last else None,
    }


def send_test(db: Session, user: User) -> str:
    s = get_settings()
    if not s.smtp_host:
        raise AppError(
            "SMTP_HOST is not set in the server .env, so no alert e-mail can be sent.",
            code="smtp_not_configured",
            status_code=409,
        )
    try:
        channels.send_email(
            user.email,
            "[Novu Deal Radar] Test e-mail",
            "This is a test alert e-mail from Novu Deal Radar. If you can read it, alert "
            "e-mail works.",
        )
    except channels.ChannelError as exc:
        raise AppError(str(exc), code="smtp_error", status_code=502) from exc
    audit.record(db, "smtp_test", entity_type="users", entity_id=user.id, user_id=user.id)
    db.commit()
    return f"Test e-mail sent to {user.email} through {s.smtp_host}:{s.smtp_port}."
