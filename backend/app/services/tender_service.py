"""Tender Radar business logic: records, pipeline stages, Go/No-Go decision, checklist,
awards, deadline reminders and the daily digest (TR-02, TR-06..TR-13)."""

import hashlib
import logging
import re
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, NotFound
from app.models.core import AIResult, StoredFile, User
from app.models.kb import KBItem
from app.models.tenders import (
    CLOSED_STAGES,
    STAGES,
    TRACKED_STAGES,
    Tender,
    TenderAward,
    TenderChecklistItem,
    TenderEvent,
    TenderFile,
)
from app.services import (
    account_service,
    notification_service,
    sector_service,
    settings_service,
)

log = logging.getLogger(__name__)
PKT = ZoneInfo("Asia/Karachi")

# Fields an adapter, a person or the AI may set on a tender.
TENDER_FIELDS = (
    "external_ref",
    "url",
    "title",
    "agency_name",
    "reference_no",
    "category",
    "published_at",
    "closing_at",
    "opening_at",
    "tender_fee",
    "bid_security",
    "bid_security_note",
    "currency",
    "method",
    "location",
    "contact",
    "eligibility",
    "required_docs",
    "description",
)
# Changes to these on a tracked tender are corrigenda (TR-11).
CORRIGENDUM_FIELDS = (
    "closing_at",
    "opening_at",
    "title",
    "bid_security",
    "bid_security_note",
    "tender_fee",
)


def _enqueue_ai_default(tender_id: uuid.UUID) -> None:
    from app.workers.tasks import process_tender

    process_tender.delay(str(tender_id))


def _enqueue_go_no_go_default(tender_id: uuid.UUID) -> None:
    from app.workers.tasks import assess_go_no_go

    assess_go_no_go.delay(str(tender_id))


# Replaced in tests so AI work runs inline.
enqueue_ai: Callable[[uuid.UUID], None] = _enqueue_ai_default
enqueue_go_no_go: Callable[[uuid.UUID], None] = _enqueue_go_no_go_default


# ------------------------------------------------------------------ dedupe and records
def dedupe_hash(
    *,
    source_key: str,
    external_ref: str | None,
    title: str | None,
    agency: str | None,
    closing_at: datetime | None,
) -> str:
    """TR-02: source + reference number, or a hash of title, agency and closing date."""
    if external_ref:
        basis = f"ref|{source_key}|{external_ref.strip().lower()}"
    else:
        closing = closing_at.astimezone(PKT).date().isoformat() if closing_at else ""
        norm = account_service.normalize_name
        basis = f"doc|{norm(title or '')}|{norm(agency or '')}|{closing}"
    return hashlib.sha256(basis.encode()).hexdigest()


def get_tender(db: Session, tender_id: uuid.UUID) -> Tender:
    tender = db.get(Tender, tender_id)
    if tender is None or tender.deleted_at is not None:
        raise NotFound("Tender not found")
    return tender


def add_event(
    db: Session, tender: Tender, type_: str, data: dict[str, Any], user: User | None = None
) -> TenderEvent:
    event = TenderEvent(
        tender_id=tender.id, type=type_, data=data, created_by=user.id if user else None
    )
    db.add(event)
    return event


def link_account(db: Session, tender: Tender) -> None:
    """TR-13: link the procuring agency to an account (created if missing) with a signal."""
    if not tender.agency_name:
        return
    account = account_service.find_or_create(db, tender.agency_name, city=tender.location)
    tender.account_id = account.id
    summary = f"Tender: {tender.title}"
    if tender.closing_at:
        summary += f" (closes {tender.closing_at.astimezone(PKT).date().isoformat()})"
    account_service.add_signal(
        db,
        account,
        signal_type="tender",
        ref_type="tender",
        ref_id=tender.id,
        summary=summary,
        score=tender.score,
    )


def apply_fields(tender: Tender, fields: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Set allowed fields; returns {field: (old, new)} for values that changed."""
    changed: dict[str, tuple[Any, Any]] = {}
    for key, value in fields.items():
        if key not in TENDER_FIELDS or value in (None, "", [], {}):
            continue
        old = getattr(tender, key)
        if isinstance(value, str):
            value = value.strip()[:1000] if key != "description" else value.strip()
        if old != value:
            setattr(tender, key, value)
            changed[key] = (old, value)
    return changed


def create_tender(
    db: Session,
    *,
    fields: dict[str, Any],
    raw_text: str,
    source_id: uuid.UUID | None,
    origin: str,
    hash_value: str,
    user: User | None = None,
    snapshot: dict[str, Any] | None = None,
) -> Tender:
    tender = Tender(
        source_id=source_id,
        origin=origin,
        dedupe_hash=hash_value,
        title=(fields.get("title") or "Untitled tender")[:1000],
        raw_text=raw_text,
        source_snapshot=snapshot or {},
        created_by=user.id if user else None,
    )
    apply_fields(tender, fields)
    db.add(tender)
    db.flush()
    link_account(db, tender)
    tag_keywords(db, tender)
    add_event(db, tender, "created", {"origin": origin}, user)
    return tender


def tag_keywords(db: Session, tender: Tender) -> list[str]:
    """SEC-01: free sector tags from sector keywords in the title and agency name."""
    text = f"{tender.title}\n{tender.agency_name or ''}"
    return sector_service.add_sectors(
        db, "tender", tender.id, sector_service.match_sectors(db, text), "keyword"
    )


def find_by_hash(db: Session, value: str) -> Tender | None:
    return db.scalar(select(Tender).where(Tender.dedupe_hash == value))


def create_manual(db: Session, data: dict[str, Any], user: User) -> Tender:
    """Add a tender by hand (URL or uploaded PDF), the fallback when a source breaks."""
    hash_value = dedupe_hash(
        source_key="manual",
        external_ref=None,
        title=data.get("title"),
        agency=data.get("agency_name"),
        closing_at=data.get("closing_at"),
    )
    if find_by_hash(db, hash_value):
        raise AppError("This tender already exists", code="duplicate_tender", status_code=409)
    tender = create_tender(
        db,
        fields=data,
        raw_text=data.get("raw_text") or data.get("description") or "",
        source_id=None,
        origin="manual",
        hash_value=hash_value,
        user=user,
    )
    if data.get("sectors"):
        sector_service.set_sectors(db, "tender", tender.id, data["sectors"])
    tender.owner_id = user.id
    db.commit()
    enqueue_ai(tender.id)
    db.refresh(tender)  # the pipeline may already have run (inline in tests)
    return tender


def attach_file(
    db: Session, tender: Tender, stored: StoredFile, kind: str, url: str | None = None
) -> TenderFile:
    link = TenderFile(tender_id=tender.id, file_id=stored.id, kind=kind, source_url=url)
    db.add(link)
    return link


def apply_corrigendum(
    db: Session, tender: Tender, fields: dict[str, Any], note: str | None = None
) -> dict[str, tuple[Any, Any]]:
    """TR-11: update changed dates or requirements; log the change and alert the owner."""
    relevant = {k: v for k, v in fields.items() if k in CORRIGENDUM_FIELDS}
    changed = apply_fields(tender, relevant)
    if not changed and not note:
        return {}
    data = {
        "changes": {k: {"old": _jsonable(o), "new": _jsonable(n)} for k, (o, n) in changed.items()},
        "note": note,
    }
    add_event(db, tender, "corrigendum", data)
    db.flush()
    if tender.stage in TRACKED_STAGES or tender.owner_id:
        recipients = _owner_and_coordinators(db, tender)
        lines = [f"{k.replace('_', ' ')}: {_fmt(o)} -> {_fmt(n)}" for k, (o, n) in changed.items()]
        if note:
            lines.append(note)
        notification_service.notify_many(
            db,
            recipients,
            event_type="tender_corrigendum",
            title=f"Corrigendum: {tender.title[:200]}",
            body="\n".join(lines),
            link=f"/tenders/{tender.id}",
            dedupe_key=f"tender_corrigendum:{tender.id}:{_digest(data)}",
        )
    return changed


# ------------------------------------------------------------------ edits and AI badges
def update_fields(db: Session, tender: Tender, changes: dict[str, Any], user: User) -> Tender:
    """Manual edits. Changing an AI-filled field stores the correction (Section 7, rule 12)."""
    owner = changes.pop("owner_id", ...)
    if owner is not ...:
        tender.owner_id = owner
    sectors = changes.pop("sectors", None)
    allowed = {k: v for k, v in changes.items() if k in TENDER_FIELDS}
    changed: dict[str, tuple[Any, Any]] = {}
    for key, value in allowed.items():
        old = getattr(tender, key)
        if old != value:
            setattr(tender, key, value)
            changed[key] = (old, value)
    if sectors is not None:
        # SEC-04: people correct the AI's sector suggestion; "sector" is the accuracy-report field.
        old_sectors = sector_service.get_sectors(db, "tender", tender.id)
        new_sectors = sector_service.set_sectors(db, "tender", tender.id, sectors)
        if sorted(old_sectors) != new_sectors:
            changed["sector"] = (old_sectors, new_sectors)
    corrected = [k for k in changed if k in (tender.ai_fields or [])]
    if corrected:
        tender.ai_fields = [f for f in tender.ai_fields if f not in corrected]
        tender.corrected_fields = sorted(set(tender.corrected_fields or []) | set(corrected))
        _store_correction(
            db,
            tender,
            {k: _jsonable(changed[k][1]) for k in corrected},
            ai_values={k: _jsonable(changed[k][0]) for k in corrected},
        )
    if "agency_name" in changed:
        link_account(db, tender)
    db.commit()
    return tender


def correct_score(db: Session, tender: Tender, score: int, reason: str | None, user: User) -> None:
    old = tender.score
    tender.score = score
    if reason:
        tender.score_reason = reason
    tender.corrected_fields = sorted(set(tender.corrected_fields or []) | {"score"})
    tender.ai_fields = [f for f in (tender.ai_fields or []) if f != "score"]
    _store_correction(
        db,
        tender,
        {"score": score, "reason": reason},
        task="tender_score",
        ai_values={"score": old},
    )
    add_event(db, tender, "ai", {"score_corrected": {"old": old, "new": score}}, user)
    db.commit()


def _store_correction(
    db: Session,
    tender: Tender,
    values: dict[str, Any],
    task: str = "tender_extract",
    ai_values: dict[str, Any] | None = None,
) -> None:
    """Saves the corrected values on the latest AI result. `_ai_values` keeps what the AI first
    said for each field (the first correction wins), `_corrected_at` when each field was last
    corrected, for the accuracy report."""
    result = db.scalar(
        select(AIResult)
        .where(AIResult.entity_id == tender.id, AIResult.task_id == task)
        .order_by(AIResult.created_at.desc())
        .limit(1)
    )
    if result is not None:
        current = dict(result.corrected_output or {})
        original = {**(ai_values or {}), **current.get("_ai_values", {})}
        now = utcnow().isoformat()
        when = {**current.get("_corrected_at", {}), **dict.fromkeys(values, now)}
        result.corrected_output = {
            **current,
            **values,
            "_ai_values": original,
            "_corrected_at": when,
        }


# ------------------------------------------------------------------ stages (TR-07, TR-08)
def change_stage(db: Session, tender: Tender, stage: str, reason: str, user: User) -> Tender:
    if stage not in STAGES:
        raise AppError(f"Unknown stage '{stage}'", code="validation_error")
    if stage == tender.stage:
        return tender
    if stage == "preparing" and tender.decision != "go":
        raise AppError(
            "A Director must record a Go decision before bid preparation starts (TR-08).",
            code="decision_required",
            status_code=409,
        )
    old = tender.stage
    tender.stage = stage
    if stage == "reviewing" and tender.owner_id is None:
        tender.owner_id = user.id
    add_event(db, tender, "stage_change", {"from": old, "to": stage, "reason": reason}, user)
    db.commit()
    return tender


def decide(db: Session, tender: Tender, decision: str, reason: str, user: User) -> Tender:
    """TR-08: the final Go/No-Go decision, made by a Director (or Admin)."""
    if decision not in ("go", "no_go"):
        raise AppError("Decision must be 'go' or 'no_go'", code="validation_error")
    tender.decision = decision
    tender.decision_reason = reason
    tender.decided_by = user.id
    tender.decided_at = utcnow()
    old = tender.stage
    tender.stage = "preparing" if decision == "go" else "not_pursued"
    add_event(db, tender, "decision", {"decision": decision, "reason": reason}, user)
    add_event(
        db,
        tender,
        "stage_change",
        {"from": old, "to": tender.stage, "reason": f"Go/No-Go decision: {reason}"},
        user,
    )
    db.commit()
    notification_service.notify_many(
        db,
        _owner_and_coordinators(db, tender),
        event_type="tender_decision",
        title=f"{'Go' if decision == 'go' else 'No-Go'}: {tender.title[:200]}",
        body=f"Decided by {user.name}: {reason}",
        link=f"/tenders/{tender.id}",
        dedupe_key=f"tender_decision:{tender.id}:{decision}:{tender.decided_at.isoformat()}",
    )
    return tender


def request_go_no_go(db: Session, tender: Tender) -> Tender:
    tender.go_no_go_status = "pending"
    db.commit()
    enqueue_go_no_go(tender.id)
    return tender


# ------------------------------------------------------------------ checklist (TR-09)
DEFAULT_CHECKLIST = (
    "Company registration certificate (SECP)",
    "National Tax Number (NTN) and sales tax registration (FBR)",
    "Active taxpayer status",
    "Affidavit of not being blacklisted",
    "Bid security",
    "Technical proposal",
    "Financial proposal",
)
_STOP = {
    "the",
    "and",
    "of",
    "for",
    "with",
    "from",
    "copy",
    "copies",
    "certificate",
    "certificates",
    "attested",
    "valid",
    "latest",
    "proof",
    "document",
    "documents",
    "bidder",
    "firm",
    "company",
    "last",
    "years",
    "year",
}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 2 and t not in _STOP}


def match_company_doc(item: str, docs: list[KBItem]) -> KBItem | None:
    """Best company document for a checklist line by shared significant words."""
    want = _tokens(item)
    best, best_score = None, 0
    for doc in docs:
        have = _tokens(f"{doc.title} {' '.join(doc.keywords or [])}")
        score = len(want & have)
        if score > best_score:
            best, best_score = doc, score
    return best if best_score >= 1 else None


def generate_checklist(db: Session, tender: Tender) -> list[TenderChecklistItem]:
    existing = list(
        db.scalars(
            select(TenderChecklistItem)
            .where(TenderChecklistItem.tender_id == tender.id)
            .order_by(TenderChecklistItem.position)
        )
    )
    have = {i.item.strip().lower() for i in existing}
    lines = list(tender.required_docs or []) or list(DEFAULT_CHECKLIST)
    docs = list(
        db.scalars(select(KBItem).where(KBItem.type == "company_doc", KBItem.deleted_at.is_(None)))
    )
    closing = tender.closing_at.astimezone(PKT).date() if tender.closing_at else None
    position = len(existing)
    for line in lines:
        if line.strip().lower() in have:
            continue
        doc = match_company_doc(line, docs)
        status, notes = "missing", None
        if doc is not None:
            expired = doc.expiry_date and closing and doc.expiry_date < closing
            status = "missing" if expired else "ready"
            if expired:
                notes = f"Matching document expires on {doc.expiry_date} (before closing)."
        item = TenderChecklistItem(
            tender_id=tender.id,
            position=position,
            item=line[:500],
            required=True,
            kb_item_id=doc.id if doc else None,
            status=status,
            notes=notes,
        )
        db.add(item)
        existing.append(item)
        position += 1
    db.commit()
    return existing


def checklist(db: Session, tender: Tender) -> list[TenderChecklistItem]:
    return list(
        db.scalars(
            select(TenderChecklistItem)
            .where(TenderChecklistItem.tender_id == tender.id)
            .order_by(TenderChecklistItem.position, TenderChecklistItem.created_at)
        )
    )


# ------------------------------------------------------------------ awards (TR-12)
def record_award(db: Session, tender: Tender, data: dict[str, Any], user: User) -> TenderAward:
    award = db.scalar(select(TenderAward).where(TenderAward.tender_id == tender.id))
    if award is None:
        award = TenderAward(tender_id=tender.id, **data)
        db.add(award)
    else:
        for k, v in data.items():
            setattr(award, k, v)
    add_event(db, tender, "award", {k: _jsonable(v) for k, v in data.items()}, user)
    db.commit()
    return award


# ------------------------------------------------------------------ alerts
def _owner_and_coordinators(db: Session, tender: Tender) -> list[User]:
    users = notification_service.users_with_roles(db, "bid_coordinator")
    if tender.owner_id and (owner := db.get(User, tender.owner_id)):
        users.insert(0, owner)
    return users


def sector_recipients(db: Session, tender: Tender) -> list[User]:
    """TR-06 / SEC-02: owners of the tender's sectors, else Directors and BD Executives."""
    return sector_service.recipients(db, sector_service.get_sectors(db, "tender", tender.id))


def maybe_alert(db: Session, tender: Tender) -> bool:
    """Instant alert when the score reaches the threshold (default 70). Sent once."""
    threshold = int(settings_service.get(db, "thresholds")["tender_alert_score"])
    if (
        tender.score is None
        or tender.score < threshold
        or tender.alerted_at is not None
        or tender.stage in CLOSED_STAGES
    ):
        return False
    closing = (
        tender.closing_at.astimezone(PKT).strftime("%d %b %Y %H:%M") if tender.closing_at else "?"
    )
    notification_service.notify_many(
        db,
        sector_recipients(db, tender),
        event_type="tender_alert",
        title=f"New tender scored {tender.score}: {tender.title[:200]}",
        body=f"{tender.agency_name or ''}\nCloses: {closing}\n{tender.score_reason or ''}".strip(),
        link=f"/tenders/{tender.id}",
        dedupe_key=f"tender_alert:{tender.id}",
    )
    tender.alerted_at = utcnow()
    db.commit()
    return True


def today_pkt(now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(PKT).date()


def send_deadline_reminders(db: Session, now: datetime | None = None) -> tuple[int, int]:
    """TR-10: 7, 3 and 1 day before closing and on the closing day, to the tender owner and
    Bid Coordinators. Idempotent: each reminder has a dedupe key (NFR-07)."""
    today = today_pkt(now)
    days: list[int] = [int(d) for d in settings_service.get(db, "tender_radar")["reminder_days"]]
    horizon = datetime.combine(today + timedelta(days=max(days) + 1), datetime.min.time(), PKT)
    start = datetime.combine(today, datetime.min.time(), PKT)
    tenders = list(
        db.scalars(
            select(Tender).where(
                Tender.deleted_at.is_(None),
                Tender.stage.in_(TRACKED_STAGES),
                Tender.closing_at.is_not(None),
                Tender.closing_at >= start,
                Tender.closing_at < horizon,
            )
        )
    )
    sent = 0
    for tender in tenders:
        assert tender.closing_at is not None
        closing_day = tender.closing_at.astimezone(PKT).date()
        left = (closing_day - today).days
        if left not in days:
            continue
        when = "today" if left == 0 else f"in {left} day{'s' if left != 1 else ''}"
        created = notification_service.notify_many(
            db,
            _owner_and_coordinators(db, tender),
            event_type="tender_deadline",
            title=f"Tender closes {when}: {tender.title[:200]}",
            body=f"Closing: {tender.closing_at.astimezone(PKT).strftime('%d %b %Y %H:%M')} PKT. "
            f"Stage: {tender.stage.replace('_', ' ')}.",
            link=f"/tenders/{tender.id}",
            dedupe_key=f"tender_deadline:{tender.id}:{closing_day.isoformat()}:{left}",
        )
        if created:
            add_event(db, tender, "reminder", {"days_left": left})
            db.commit()
        sent += created
    return len(tenders), sent


def send_daily_digest(db: Session, now: datetime | None = None) -> tuple[int, int]:
    """TR-06: daily 09:00 digest of new tenders scored above the digest threshold (40)."""
    now = now or utcnow()
    threshold = int(settings_service.get(db, "thresholds")["tender_digest_score"])
    since = now - timedelta(days=1)
    tenders = list(
        db.scalars(
            select(Tender)
            .where(
                Tender.deleted_at.is_(None),
                Tender.created_at >= since,
                Tender.score.is_not(None),
                Tender.score > threshold,
            )
            .order_by(Tender.score.desc())
        )
    )
    if not tenders:
        return 0, 0
    lines = []
    for t in tenders[:50]:
        closing = t.closing_at.astimezone(PKT).strftime("%d %b") if t.closing_at else "?"
        lines.append(f"[{t.score}] {t.title[:150]} - {t.agency_name or '?'} (closes {closing})")
    if len(tenders) > 50:
        lines.append(f"... and {len(tenders) - 50} more in the Tenders list.")
    recipients = notification_service.users_with_roles(
        db, "admin", "director", "architect", "bd_executive", "bid_coordinator"
    )
    day = today_pkt(now).isoformat()
    sent = notification_service.notify_many(
        db,
        recipients,
        event_type="tender_digest",
        title=f"Tender digest {day}: {len(tenders)} new tender(s) scored above {threshold}",
        body="\n".join(lines),
        link="/tenders?sort=-score",
        dedupe_key=f"tender_digest:{day}",
    )
    return len(tenders), sent


def today_summary(db: Session, user: User, now: datetime | None = None) -> dict[str, Any]:
    """Data for the Today screen: new high-score tenders and deadlines this week."""
    now = now or utcnow()
    threshold = int(settings_service.get(db, "thresholds")["tender_alert_score"])
    high = list(
        db.scalars(
            select(Tender)
            .where(
                Tender.deleted_at.is_(None),
                Tender.created_at >= now - timedelta(days=3),
                Tender.score >= threshold,
                Tender.stage.not_in(CLOSED_STAGES),
            )
            .order_by(Tender.score.desc())
            .limit(10)
        )
    )
    week = list(
        db.scalars(
            select(Tender)
            .where(
                Tender.deleted_at.is_(None),
                Tender.stage.in_(TRACKED_STAGES),
                Tender.closing_at >= now,
                Tender.closing_at < now + timedelta(days=7),
            )
            .order_by(Tender.closing_at)
            .limit(20)
        )
    )
    mine = db.scalar(
        select(func.count())
        .select_from(Tender)
        .where(
            Tender.deleted_at.is_(None),
            Tender.owner_id == user.id,
            Tender.stage.not_in(CLOSED_STAGES),
        )
    )
    return {"high_score": high, "deadlines_this_week": week, "my_open_tenders": mine or 0}


def search_filter(q: str) -> Any:
    like = f"%{q}%"
    return or_(
        Tender.title.ilike(like),
        Tender.agency_name.ilike(like),
        Tender.external_ref.ilike(like),
        Tender.reference_no.ilike(like),
    )


# ------------------------------------------------------------------ helpers
def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _digest(value: Any) -> str:
    return hashlib.sha256(str(value).encode()).hexdigest()[:16]


def _fmt(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(PKT).strftime("%d %b %Y %H:%M")
    return "-" if value in (None, "") else str(value)
