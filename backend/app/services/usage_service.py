"""Pilot usage report (ENG-04) and the page views behind it.

The app records each screen a user opens (`page_views`, ids replaced by ':id'). The report
counts, per user and per week (Monday to Sunday, Pakistan time):

- logins: audit entries with action "login";
- active days: days with a login or an opened screen (pilot exit criterion: 4 of 5 days);
- screens used: distinct screens opened;
- tenders reviewed: distinct tenders opened or changed;
- Go/No-Go decisions: tender changes that set `decision`;
- inquiries handled: distinct inquiries the user created or changed;
- AI corrections: changes to AI-extracted fields of tenders and regulatory items (the change
  updates `corrected_fields`).
"""

import re
import statistics
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError
from app.models.assist import Inquiry
from app.models.core import AuditLog, User
from app.models.pilot import PageView

PKT = ZoneInfo("Asia/Karachi")
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_PATH = re.compile(r"^/[A-Za-z0-9/_\-:.]*$")
REPEAT_SECONDS = 30
METRICS = (
    "logins",
    "active_days",
    "screens",
    "tenders_reviewed",
    "decisions",
    "inquiries_handled",
    "ai_corrections",
)


def normalise(path: str) -> tuple[str, uuid.UUID | None]:
    """'/tenders/<uuid>?tab=x' -> ('/tenders/:id', <uuid>)."""
    path = (path or "").split("?", 1)[0].split("#", 1)[0].strip() or "/"
    found = _UUID.search(path)
    entity = uuid.UUID(found.group(0)) if found else None
    screen = _UUID.sub(":id", path).rstrip("/") or "/"
    if not _PATH.match(screen) or screen.startswith("/api") or ".." in screen:
        raise AppError("Not an app page", code="validation_error")
    return screen[:300], entity


def record_view(db: Session, user: User, path: str) -> bool:
    """Store one opened screen; the same screen again within 30 seconds is not counted twice.
    Returns True when stored."""
    screen, entity = normalise(path)
    since = utcnow() - timedelta(seconds=REPEAT_SECONDS)
    repeat = db.scalar(
        select(PageView.id)
        .where(
            PageView.user_id == user.id,
            PageView.path == screen,
            PageView.entity_id.is_(None) if entity is None else PageView.entity_id == entity,
            PageView.at >= since,
        )
        .limit(1)
    )
    if repeat:
        return False
    db.add(PageView(user_id=user.id, path=screen, entity_id=entity, at=utcnow()))
    db.commit()
    return True


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _pkt_day(at: datetime) -> date:
    return at.astimezone(PKT).date()


def report(db: Session, weeks: int = 6, today: date | None = None) -> dict[str, Any]:
    today = today or utcnow().astimezone(PKT).date()
    first = week_start(today) - timedelta(weeks=weeks - 1)
    starts = [first + timedelta(weeks=i) for i in range(weeks)]
    since = datetime.combine(first, datetime.min.time(), tzinfo=PKT).astimezone(UTC)

    stats: dict[uuid.UUID, dict[date, dict[str, Any]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(set))
    )

    def bucket(user_id: uuid.UUID, at: datetime) -> dict[str, Any]:
        return stats[user_id][week_start(_pkt_day(at))]

    screen_views: dict[str, int] = defaultdict(int)
    screen_users: dict[str, set[uuid.UUID]] = defaultdict(set)
    for view in db.scalars(select(PageView).where(PageView.at >= since)):
        b = bucket(view.user_id, view.at)
        b["active_days"].add(_pkt_day(view.at))
        b["screens"].add(view.path)
        if view.path == "/tenders/:id" and view.entity_id:
            b["tenders_reviewed"].add(view.entity_id)
        screen_views[view.path] += 1
        screen_users[view.path].add(view.user_id)

    audits = db.scalars(
        select(AuditLog).where(
            AuditLog.at >= since,
            AuditLog.user_id.is_not(None),
            AuditLog.entity_type.in_(("users", "tenders", "inquiries", "regulatory_items")),
        )
    )
    for entry in audits:
        assert entry.user_id is not None
        b = bucket(entry.user_id, entry.at)
        after = entry.after or {}
        if entry.action == "login":
            b["logins"].add(entry.id)
            b["active_days"].add(_pkt_day(entry.at))
        elif entry.entity_type == "tenders" and entry.action == "update":
            b["tenders_reviewed"].add(entry.entity_id)
            if after.get("decision"):
                b["decisions"].add(entry.id)
            if "corrected_fields" in after:
                b["ai_corrections"].add(entry.id)
        elif entry.entity_type == "regulatory_items" and "corrected_fields" in after:
            b["ai_corrections"].add(entry.id)
        elif entry.entity_type == "inquiries" and entry.action in ("create", "update"):
            b["inquiries_handled"].add(entry.entity_id)

    users = {u.id: u for u in db.scalars(select(User))}
    rows = []
    for user in sorted(users.values(), key=lambda u: u.name.lower()):
        if user.id not in stats and not user.is_active:
            continue
        per_week = []
        totals = dict.fromkeys(METRICS, 0)
        for start in starts:
            b = stats.get(user.id, {}).get(start, {})
            counts = {m: len(b.get(m, ())) for m in METRICS}
            for m in METRICS:
                totals[m] += counts[m]
            per_week.append({"week": start, **counts})
        rows.append(
            {
                "user_id": user.id,
                "name": user.name,
                "email": user.email,
                "roles": list(user.roles or []),
                "is_active": user.is_active,
                "weeks": per_week,
                "totals": totals,
            }
        )

    leads = list(
        db.scalars(
            select(Inquiry).where(Inquiry.received_at >= since).order_by(Inquiry.received_at)
        )
    )
    minutes = sorted(
        (i.first_contact_at - i.received_at).total_seconds() / 60
        for i in leads
        if i.first_contact_at is not None
    )
    speed = {
        "inquiries": len(leads),
        "contacted": len(minutes),
        "median_minutes": round(statistics.median(minutes), 1) if minutes else None,
        "within_hour": sum(1 for m in minutes if m <= 60),
    }

    top = sorted(screen_views.items(), key=lambda kv: kv[1], reverse=True)[:25]
    return {
        "weeks": starts,
        "speed_to_lead": speed,
        "users": rows,
        "screens": [
            {"path": path, "views": views, "users": len(screen_users[path])} for path, views in top
        ],
    }
