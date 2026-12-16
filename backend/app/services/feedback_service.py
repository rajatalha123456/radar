"""In-app "Report a problem / Suggestion" (ENG-03).

Any logged-in user sends a short text from any page; the page address and (optionally) a
screenshot image come with it. Admins triage the list: new -> triaged -> fixed / won't fix.
"""

import uuid
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFound
from app.models.core import StoredFile, User
from app.models.pilot import FEEDBACK_KINDS, FEEDBACK_STATUSES, Feedback
from app.services import file_service, notification_service

SCREENSHOT_MAX_BYTES = 5 * 1024 * 1024
SCREENSHOT_MIME = {"image/png", "image/jpeg"}


def _page_url(value: str) -> str:
    """Keep only the path and query of the page: never another site's address."""
    parts = urlsplit((value or "").strip())
    path = "/" + parts.path.lstrip("/")
    return (path + (f"?{parts.query}" if parts.query else ""))[:500]


def create(
    db: Session,
    user: User,
    *,
    kind: str,
    text: str,
    page_url: str,
    user_agent: str | None = None,
    screenshot: tuple[bytes, str] | None = None,
) -> Feedback:
    text = (text or "").strip()
    if kind not in FEEDBACK_KINDS:
        raise AppError("Choose 'problem' or 'suggestion'", code="validation_error")
    if len(text) < 3:
        raise AppError("Write a few words about the problem", code="validation_error")
    if len(text) > 5000:
        raise AppError("Keep it under 5000 characters", code="validation_error")
    file_id = None
    if screenshot is not None:
        data, name = screenshot
        if len(data) > SCREENSHOT_MAX_BYTES:
            raise AppError("Screenshot larger than 5 MB", code="file_too_large", status_code=413)
        if file_service.detect_type(data, name).mime not in SCREENSHOT_MIME:
            raise AppError(
                "The screenshot must be a PNG or JPEG image",
                code="unsupported_file_type",
                status_code=415,
            )
        file_id = file_service.save_upload(db, data, name).id
    item = Feedback(
        user_id=user.id,
        kind=kind,
        text=text,
        page_url=_page_url(page_url),
        user_agent=(user_agent or "")[:300] or None,
        screenshot_file_id=file_id,
    )
    db.add(item)
    db.commit()
    label = "Problem" if kind == "problem" else "Suggestion"
    notification_service.notify_admins(
        db,
        event_type="feedback",
        title=f"{label} from {user.name}: {text[:120]}",
        body=f"Page: {item.page_url}",
        link="/admin/feedback",
        dedupe_key=f"feedback:{item.id}",
    )
    return item


def get(db: Session, feedback_id: uuid.UUID) -> Feedback:
    item = db.get(Feedback, feedback_id)
    if item is None:
        raise NotFound("Feedback not found")
    return item


def list_items(
    db: Session, *, status: str | None, offset: int, limit: int
) -> tuple[list[dict[str, Any]], int]:
    query = select(Feedback, User).outerjoin(User, User.id == Feedback.user_id)
    count = select(func.count(Feedback.id))
    if status:
        query = query.where(Feedback.status == status)
        count = count.where(Feedback.status == status)
    rows = db.execute(query.order_by(Feedback.created_at.desc()).offset(offset).limit(limit))
    items = [
        {
            **{c: getattr(f, c) for c in _FIELDS},
            "user_name": u.name if u else None,
            "user_email": u.email if u else None,
        }
        for f, u in rows
    ]
    return items, int(db.scalar(count) or 0)


_FIELDS = (
    "id",
    "kind",
    "page_url",
    "text",
    "screenshot_file_id",
    "user_agent",
    "status",
    "admin_note",
    "created_at",
    "updated_at",
)


def as_dict(db: Session, item: Feedback) -> dict[str, Any]:
    author = db.get(User, item.user_id) if item.user_id else None
    return {
        **{c: getattr(item, c) for c in _FIELDS},
        "user_name": author.name if author else None,
        "user_email": author.email if author else None,
    }


def counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(Feedback.status, func.count(Feedback.id)).group_by(Feedback.status))
    out = dict.fromkeys(FEEDBACK_STATUSES, 0)
    out.update({status: int(n) for status, n in rows})
    return out


def update(db: Session, item: Feedback, changes: dict[str, Any]) -> Feedback:
    status = changes.get("status")
    if status is not None:
        if status not in FEEDBACK_STATUSES:
            raise AppError("Unknown status", code="validation_error")
        item.status = status
    if "admin_note" in changes:
        note = (changes["admin_note"] or "").strip()
        item.admin_note = note[:5000] or None
    db.commit()
    return item


def screenshot(db: Session, item: Feedback) -> StoredFile:
    if item.screenshot_file_id is None:
        raise NotFound("This report has no screenshot")
    stored = db.get(StoredFile, item.screenshot_file_id)
    if stored is None:
        raise NotFound("Screenshot not found")
    return stored


def is_screenshot(db: Session, file_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(select(Feedback.id).where(Feedback.screenshot_file_id == file_id).limit(1))
    )
