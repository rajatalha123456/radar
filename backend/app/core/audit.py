"""Audit log of all writes, approvals, outbound sends and logins (CORE-05).

Writes are captured automatically by a SQLAlchemy `before_flush` hook so that no service can
forget to log. Logins, approvals and sends are recorded explicitly with `record()`.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.core.db import Base
from app.core.logging import client_ip_var, current_user_id_var

# Tables that are logs or derived data themselves; auditing them would only add noise.
_SKIP_TABLES = {
    "audit_logs",
    "job_runs",
    "ai_results",
    "ai_usage",
    "kb_chunks",
    "notifications",
    "page_views",
}
# Never copy these values into the audit log.
_REDACT_COLUMNS = {"password_hash", "totp_secret"}
# Derived or polling values (nightly warmth, mailbox poll position) would flood the log (D-88).
_SKIP_COLUMNS = {
    "embedding",
    "created_at",
    "updated_at",
    "last_login_at",
    "warmth_score",
    "state",
    "last_polled_at",
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def snapshot(obj: Base) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for attr in inspect(obj).mapper.column_attrs:
        key = attr.key
        if key in _SKIP_COLUMNS:
            continue
        out[key] = "***" if key in _REDACT_COLUMNS else _jsonable(getattr(obj, key))
    return out


def _changes(obj: Base) -> tuple[dict[str, Any], dict[str, Any]]:
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    state = inspect(obj)
    for attr in state.mapper.column_attrs:
        key = attr.key
        if key in _SKIP_COLUMNS:
            continue
        hist = state.attrs[key].history
        if not hist.has_changes():
            continue
        old = hist.deleted[0] if hist.deleted else None
        new = hist.added[0] if hist.added else None
        if key in _REDACT_COLUMNS:
            old, new = "***", "***"
        before[key] = _jsonable(old)
        after[key] = _jsonable(new)
    return before, after


def record(
    session: Session,
    action: str,
    *,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    user_id: uuid.UUID | None = None,
) -> None:
    """Explicit audit entry for logins, approvals and outbound sends."""
    from app.models.core import AuditLog

    session.add(
        AuditLog(
            user_id=user_id or acting_user_id(session),
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
            ip=client_ip_var.get(),
        )
    )


def acting_user_id(session: Session) -> uuid.UUID | None:
    return session.info.get("user_id") or current_user_id_var.get()


@event.listens_for(Session, "before_flush")
def _audit_before_flush(session: Session, _ctx: Any, _instances: Any) -> None:
    from app.models.core import AuditLog

    user_id = acting_user_id(session)
    ip = client_ip_var.get()
    entries: list[AuditLog] = []

    for obj in list(session.new):
        if not isinstance(obj, Base) or obj.__tablename__ in _SKIP_TABLES:
            continue
        if obj.id is None:
            obj.id = uuid.uuid4()
        if obj.created_by is None and user_id is not None:
            obj.created_by = user_id
        entries.append(
            AuditLog(
                user_id=user_id,
                action="create",
                entity_type=obj.__tablename__,
                entity_id=obj.id,
                before=None,
                after=snapshot(obj),
                ip=ip,
            )
        )

    for obj in list(session.dirty):
        if not isinstance(obj, Base) or obj.__tablename__ in _SKIP_TABLES:
            continue
        if not session.is_modified(obj, include_collections=False):
            continue
        before, after = _changes(obj)
        if not after:
            continue
        action = (
            "delete" if before.get("deleted_at") is None and after.get("deleted_at") else "update"
        )
        entries.append(
            AuditLog(
                user_id=user_id,
                action=action,
                entity_type=obj.__tablename__,
                entity_id=obj.id,
                before=before,
                after=after,
                ip=ip,
            )
        )

    for obj in list(session.deleted):
        if not isinstance(obj, Base) or obj.__tablename__ in _SKIP_TABLES:
            continue
        entries.append(
            AuditLog(
                user_id=user_id,
                action="delete",
                entity_type=obj.__tablename__,
                entity_id=obj.id,
                before=snapshot(obj),
                after=None,
                ip=ip,
            )
        )

    session.add_all(entries)
