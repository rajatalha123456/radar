"""Content Studio (CS-01..CS-03).

Drafts of LinkedIn posts, newsletter items and client advisories are made by AI from a
regulatory item, an anonymised case study, a product or a person's own angle. They move
through the content calendar: idea -> draft -> approved -> published. A Director or Admin
approves; "published" is set by hand after a person has posted the text themselves.

The system never posts to any social network: approved text is copied with one click (CS-03).
Case studies under NDA are refused; client and contact names are removed before the text goes
to the AI (and the LLMService redactor removes people's names as well).
"""

import re
import uuid
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Account
from app.models.content import CONTENT_SOURCES, CONTENT_TYPES, ContentItem
from app.models.core import User
from app.models.kb import KBItem
from app.models.regulatory import RegulatoryItem
from app.services import kb_service, notification_service

SOURCE_CHARS = 6000


def _enqueue_default(item_id: uuid.UUID) -> None:
    from app.workers.tasks import content_draft

    content_draft.delay(str(item_id))


enqueue_draft: Callable[[uuid.UUID], None] = _enqueue_default


def get_item(db: Session, item_id: uuid.UUID) -> ContentItem:
    item = db.get(ContentItem, item_id)
    if item is None:
        raise NotFound("Content item not found")
    return item


# ------------------------------------------------------------------ sources
def _case_study_text(db: Session, kb: KBItem) -> str:
    """Anonymise a won project: the client and any known account names become [CLIENT]."""
    text = f"{kb.title}\n\n{kb.body or ''}"
    names = [str(v) for k, v in (kb.attributes or {}).items() if "client" in k.lower() and v]
    names += [
        a
        for a in db.scalars(select(Account.name).where(Account.deleted_at.is_(None)))
        if len(a) >= 4
    ]
    for name in sorted(set(names), key=len, reverse=True):
        if name.lower() in text.lower():
            text = re.sub(re.escape(name), "[CLIENT]", text, flags=re.IGNORECASE)
    return text


def source_text(db: Session, source_type: str, source_id: uuid.UUID | None) -> tuple[str, str]:
    """(title, text) of the source; raises if it may not be used."""
    if source_type == "manual" or source_id is None:
        if source_type != "manual":
            raise AppError("Choose the source item", code="validation_error")
        return "", ""
    if source_type == "regulatory":
        reg = db.get(RegulatoryItem, source_id)
        if reg is None:
            raise AppError("Regulatory item not found", code="validation_error")
        parts = [
            f"Regulator: {reg.regulator}",
            f"Reference: {reg.ref_no}" if reg.ref_no else "",
            f"Title: {reg.title}",
            f"Published: {reg.published_at.date()}" if reg.published_at else "",
            f"Summary: {reg.summary}" if reg.summary else "",
            "Deadlines: "
            + "; ".join(f"{d.get('date')} {d.get('what') or ''}".strip() for d in reg.deadlines)
            if reg.deadlines
            else "",
            "Text: " + (reg.raw_text or "")[:SOURCE_CHARS],
        ]
        return reg.title[:300], "\n".join(p for p in parts if p)
    kb = db.get(KBItem, source_id)
    if kb is None or kb.deleted_at is not None:
        raise AppError("Knowledge-base item not found", code="validation_error")
    if source_type == "case_study":
        if kb.type != "case_study":
            raise AppError("Choose a case study", code="validation_error")
        if kb.is_nda:
            raise Conflict("This case study is under NDA and cannot be used for marketing")
        return kb.title[:300], _case_study_text(db, kb)[:SOURCE_CHARS]
    if source_type == "product":
        if kb.type != "product":
            raise AppError("Choose a product", code="validation_error")
        return kb.title[:300], f"{kb.title}\n\n{kb.body or ''}"[:SOURCE_CHARS]
    raise AppError(f"Unknown source '{source_type}'", code="validation_error")


# ------------------------------------------------------------------ CRUD
def create_item(db: Session, data: dict[str, Any], user: User) -> ContentItem:
    if data["type"] not in CONTENT_TYPES:
        raise AppError(f"Unknown content type '{data['type']}'", code="validation_error")
    source_type = data.get("source_type") or "manual"
    if source_type not in CONTENT_SOURCES:
        raise AppError(f"Unknown source '{source_type}'", code="validation_error")
    source_title, _ = source_text(db, source_type, data.get("source_id"))
    title = (data.get("title") or source_title or "").strip()
    if not title:
        raise AppError("Give the idea a title", code="validation_error")
    item = ContentItem(
        type=data["type"],
        source_type=source_type,
        source_id=data.get("source_id") if source_type != "manual" else None,
        title=title[:300],
        brief=data.get("brief"),
        body=(data.get("body") or "").strip(),
        planned_for=data.get("planned_for"),
        owner_id=user.id,
        created_by=user.id,
    )
    item.status = "draft" if item.body else "idea"
    db.add(item)
    db.commit()
    if data.get("generate"):
        request_draft(db, item)
    return item


def update_item(db: Session, item: ContentItem, changes: dict[str, Any]) -> ContentItem:
    if item.status == "published" and ("body" in changes or "title" in changes):
        raise Conflict("Published content is kept as it was posted")
    if changes.get("title"):
        item.title = changes["title"].strip()[:300]
    for key in ("brief", "planned_for"):
        if key in changes:
            setattr(item, key, changes[key])
    if "body" in changes and changes["body"] is not None and changes["body"] != item.body:
        item.body = changes["body"]
        if item.status == "approved":
            # The approved text changed: it needs approval again.
            item.status = "draft"
            item.approved_by = None
            item.approved_at = None
        elif item.status == "idea" and item.body.strip():
            item.status = "draft"
    db.commit()
    return item


def delete_item(db: Session, item: ContentItem) -> None:
    if item.status == "published":
        raise Conflict("Published content is kept for the record")
    db.delete(item)
    db.commit()


def request_draft(db: Session, item: ContentItem) -> ContentItem:
    if item.status in ("approved", "published"):
        raise Conflict("Approved or published content is not regenerated")
    if item.source_type == "manual" and not (item.brief or "").strip():
        raise AppError("Write the angle first: AI needs something to start from", code="no_brief")
    source_text(db, item.source_type, item.source_id)  # refuse NDA material up front
    item.ai_status = "pending"
    item.ai_error = None
    db.commit()
    enqueue_draft(item.id)
    return item


def generate(db: Session, item_id: uuid.UUID, llm: LLMService | None = None) -> str:
    item = db.get(ContentItem, item_id)
    if item is None:
        return "deleted"
    if item.status in ("approved", "published"):
        item.ai_status = "done"
        db.commit()
        return "skipped"
    try:
        _, text = source_text(db, item.source_type, item.source_id)
    except (AppError, Conflict) as exc:
        item.ai_status, item.ai_error = "needs_review", exc.message
        db.commit()
        return item.ai_status
    try:
        run = (llm or LLMService(db)).run(
            "content_draft",
            {
                "content_type": item.type,
                "source_type": item.source_type,
                "angle": item.brief or "(none: choose the most useful angle for our audience)",
                "source": text or "(no source: use the angle only)",
            },
            data_level="internal",
            known_names=kb_service.known_names(db),
            entity_type="content_item",
            entity_id=item.id,
        )
    except AIUnavailable as exc:
        item.ai_status, item.ai_error = "ai_unavailable", str(exc)[:2000]
        db.commit()
        return item.ai_status
    except (QuotaWait, QuotaExhausted) as exc:
        item.ai_status, item.ai_error = "waiting_quota", str(exc)[:2000]
        db.commit()
        raise
    if run.status == "waiting_quota":
        item.ai_status = "waiting_quota"
        db.commit()
        assert run.retry_at is not None
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        item.ai_status = "needs_review"
        item.ai_error = ("content_draft: " + "; ".join(run.errors[-3:]))[:2000]
        db.commit()
        return item.ai_status
    out = run.output
    body = str(out.get("body") or "").strip()
    cta = str(out.get("call_to_action") or "").strip()
    if cta and cta not in body:
        body += "\n\n" + cta
    tags = [t if t.startswith("#") else f"#{t}" for t in out.get("hashtags") or []]
    if tags and item.type == "linkedin":
        body += "\n\n" + " ".join(tags)
    item.body = body
    if not item.title or item.title == "Untitled":
        item.title = str(out.get("title") or item.title)[:300]
    item.status = "draft"
    item.ai_status = "done"
    item.ai_error = None
    db.commit()
    return "done"


# ------------------------------------------------------------------ calendar (CS-02)
def submit(db: Session, item: ContentItem, user: User) -> ContentItem:
    if item.status != "draft" or not item.body.strip():
        raise Conflict("Only a draft with text can be sent for approval")
    reviewers = notification_service.users_with_roles(db, "director")
    notification_service.notify_many(
        db,
        [u for u in reviewers if u.id != user.id],
        event_type="content_review",
        title=f"Content to approve: {item.title}",
        body=f"{item.type} by {user.name}",
        link=f"/content?item={item.id}",
        dedupe_key=f"content_review:{item.id}:{utcnow().date()}",
    )
    return item


def approve(db: Session, item: ContentItem, user: User) -> ContentItem:
    if not has_permission(user.roles, Area.CONTENT, Level.A):
        raise Forbidden("Only a Director or Admin can approve content")
    if item.status != "draft" or not item.body.strip():
        raise Conflict("Only a draft with text can be approved")
    item.status = "approved"
    item.approved_by = user.id
    item.approved_at = utcnow()
    db.commit()
    return item


def mark_published(
    db: Session, item: ContentItem, user: User, url: str | None, published_on: date | None
) -> ContentItem:
    """Set by hand after a person posted the approved text (nothing is posted by the system)."""
    if item.status != "approved":
        raise Conflict("Only approved content can be marked as published")
    if url and not re.match(r"^https://", url):
        raise AppError("The link must start with https://", code="validation_error")
    item.status = "published"
    item.published_url = url or None
    item.published_at = utcnow()
    if published_on and published_on != item.published_at.date():
        from datetime import datetime, time

        from app.services.business_days import PKT

        item.published_at = datetime.combine(published_on, time(12, 0), PKT)
    db.commit()
    return item


def calendar(db: Session, start: date, days: int = 42) -> list[ContentItem]:
    end = start + timedelta(days=days)
    return list(
        db.scalars(
            select(ContentItem)
            .where(ContentItem.planned_for >= start, ContentItem.planned_for < end)
            .order_by(ContentItem.planned_for, ContentItem.created_at)
        )
    )


def requeue_pending(db: Session) -> int:
    ids = list(
        db.scalars(
            select(ContentItem.id)
            .where(
                ContentItem.ai_status.in_(("pending", "waiting_quota", "ai_unavailable")),
                ContentItem.updated_at >= utcnow() - timedelta(days=7),
            )
            .limit(50)
        )
    )
    for item_id in ids:
        enqueue_draft(item_id)
    return len(ids)


def item_rows(db: Session, items: list[ContentItem]) -> list[dict[str, Any]]:
    users = {u.id: u.name for u in db.scalars(select(User))}
    return [
        {
            "id": i.id,
            "type": i.type,
            "source_type": i.source_type,
            "source_id": i.source_id,
            "title": i.title,
            "brief": i.brief,
            "body": i.body,
            "status": i.status,
            "planned_for": i.planned_for,
            "published_at": i.published_at,
            "published_url": i.published_url,
            "owner_id": i.owner_id,
            "owner_name": users.get(i.owner_id) if i.owner_id else None,
            "approved_by_name": users.get(i.approved_by) if i.approved_by else None,
            "approved_at": i.approved_at,
            "ai_status": i.ai_status,
            "ai_error": i.ai_error,
            "created_at": i.created_at,
            "updated_at": i.updated_at,
        }
        for i in items
    ]
