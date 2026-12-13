"""Tender AI quality report: extraction accuracy from saved corrections, and alert latency.

Supports the Phase 1 acceptance criteria "≥90% field accuracy" and "alert within 1 hour".

Extraction accuracy, per field, over the latest N tenders the AI extracted:
- *filled*: the AI filled the field (it is in `ai_fields`, or it was later corrected).
- *corrected*: a person changed the AI value (the field is in `corrected_fields`; the original
  AI value and the correction are in `ai_results.corrected_output`).
- *accuracy* = 1 - corrected / filled. An AI value nobody changed counts as right, so the
  figure is only meaningful for reviewed tenders: those with an owner, a correction, or a stage
  past "new". Both figures are reported.

Alert latency, over the latest N alerted tenders (sample tenders excluded):
- crawl -> alert: from when the tender was found (`created_at`) to the alert (`alerted_at`,
  or the first notification actually sent when that is available).
- published -> alert: from the portal's publication time. Most portals publish only a date,
  which counts as 00:00 Pakistan time, so this figure is an upper bound.
"""

import statistics
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models.core import AIResult, Notification
from app.models.kb import KBItem
from app.models.sectors import EntitySector
from app.models.tenders import Tender
from app.services import sector_service
from app.services.tender_service import PKT

EXTRACT_FIELDS = (
    "agency_name",
    "title",
    "reference_no",
    "sector",
    "category",
    "published_at",
    "closing_at",
    "opening_at",
    "tender_fee",
    "bid_security",
    "currency",
    "method",
    "location",
    "contact",
    "eligibility",
    "required_docs",
)
COUNTS = ("filled", "corrected", "filled_reviewed", "corrected_reviewed")
ALERT_TARGET_SECONDS = 3600
ACCURACY_TARGET = 0.9


def _reviewed(t: Tender) -> bool:
    return bool(t.owner_id or t.corrected_fields or t.stage != "new")


def _ratio(filled: int, corrected: int) -> float | None:
    return round(1 - corrected / filled, 4) if filled else None


def extraction_accuracy(db: Session, limit: int = 50) -> dict[str, Any]:
    extracted = exists().where(
        AIResult.entity_id == Tender.id,
        AIResult.task_id == "tender_extract",
        AIResult.status == "ok",
    )
    tenders = list(
        db.scalars(
            select(Tender)
            .where(Tender.deleted_at.is_(None), extracted)
            .order_by(Tender.created_at.desc())
            .limit(limit)
        )
    )
    fields: list[dict[str, Any]] = []
    totals: dict[str, int] = dict.fromkeys(COUNTS, 0)
    for field in EXTRACT_FIELDS:
        row: dict[str, int] = dict.fromkeys(totals, 0)
        for t in tenders:
            corrected = field in (t.corrected_fields or [])
            if not (corrected or field in (t.ai_fields or [])):
                continue
            row["filled"] += 1
            row["corrected"] += int(corrected)
            if _reviewed(t):
                row["filled_reviewed"] += 1
                row["corrected_reviewed"] += int(corrected)
        for key in totals:
            totals[key] += row[key]
        fields.append(
            {
                "field": field,
                **row,
                "accuracy": _ratio(row["filled"], row["corrected"]),
                "accuracy_reviewed": _ratio(row["filled_reviewed"], row["corrected_reviewed"]),
            }
        )
    return {
        "tenders": len(tenders),
        "reviewed": sum(1 for t in tenders if _reviewed(t)),
        "target": ACCURACY_TARGET,
        "overall": {
            **totals,
            "accuracy": _ratio(totals["filled"], totals["corrected"]),
            "accuracy_reviewed": _ratio(totals["filled_reviewed"], totals["corrected_reviewed"]),
        },
        "fields": [f for f in fields if f["filled"]],
        "recent_corrections": _recent_corrections(db, tenders),
    }


def _recent_corrections(
    db: Session, tenders: list[Tender], limit: int = 20
) -> list[dict[str, Any]]:
    by_id = {t.id: t for t in tenders if t.corrected_fields}
    if not by_id:
        return []
    results = db.scalars(
        select(AIResult)
        .where(
            AIResult.entity_id.in_(by_id),
            AIResult.task_id.in_(("tender_extract", "tender_score")),
            AIResult.corrected_output.is_not(None),
        )
        .order_by(AIResult.created_at.desc())
    )
    rows: list[tuple[str, dict[str, Any]]] = []
    for r in results:
        tender = by_id[r.entity_id]  # type: ignore[index]
        out = r.corrected_output or {}
        original = out.get("_ai_values", {})
        when = out.get("_corrected_at", {})
        fallback = r.updated_at.isoformat()  # corrections saved before `_corrected_at` existed
        for field, value in out.items():
            if field.startswith("_") or field == "reason":
                continue
            row = {
                "tender_id": tender.id,
                "title": tender.title,
                "field": field,
                "ai_value": original.get(field),
                "corrected_value": value,
            }
            rows.append((when.get(field, fallback), row))
    # Newest correction first, whatever the age of the AI result it corrects.
    rows.sort(key=lambda pair: pair[0], reverse=True)
    return [row for _, row in rows[:limit]]


def _stats(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"median": None, "p90": None, "max": None}
    ordered = sorted(values)
    p90 = ordered[min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))]
    return {"median": statistics.median(ordered), "p90": p90, "max": ordered[-1]}


def alert_latency(db: Session, limit: int = 50) -> dict[str, Any]:
    tenders = list(
        db.scalars(
            select(Tender)
            .where(
                Tender.deleted_at.is_(None),
                Tender.alerted_at.is_not(None),
                Tender.origin != "sample",
            )
            .order_by(Tender.alerted_at.desc())
            .limit(limit)
        )
    )
    first_sent: dict[uuid.UUID, datetime] = {}
    if tenders:
        links = {f"/tenders/{t.id}": t.id for t in tenders}
        sent = db.execute(
            select(Notification.link, func.min(Notification.sent_at))
            .where(
                Notification.type == "tender_alert",
                Notification.link.in_(links),
                Notification.sent_at.is_not(None),
            )
            .group_by(Notification.link)
        )
        first_sent = {links[link]: at for link, at in sent if link and at}
    items, crawl, published = [], [], []
    for t in tenders:
        alert_at = first_sent.get(t.id) or t.alerted_at
        assert alert_at is not None
        c = (alert_at - t.created_at).total_seconds()
        p = (alert_at - t.published_at).total_seconds() if t.published_at else None
        date_only = bool(
            t.published_at
            and t.published_at.astimezone(PKT).time().replace(microsecond=0) == datetime.min.time()
        )
        crawl.append(c)
        if p is not None:
            published.append(p)
        items.append(
            {
                "tender_id": t.id,
                "title": t.title,
                "origin": t.origin,
                "score": t.score,
                "published_at": t.published_at,
                "crawled_at": t.created_at,
                "alerted_at": alert_at,
                "crawl_to_alert_seconds": round(c),
                "published_to_alert_seconds": round(p) if p is not None else None,
                "published_date_only": date_only,
            }
        )
    return {
        "count": len(items),
        "target_seconds": ALERT_TARGET_SECONDS,
        "within_target": sum(1 for c in crawl if c <= ALERT_TARGET_SECONDS),
        "crawl_to_alert": _stats(crawl),
        "published_to_alert": _stats(published),
        "items": items,
    }


def tender_quality(db: Session, limit: int = 50) -> dict[str, Any]:
    return {
        "extraction": extraction_accuracy(db, limit),
        "alerts": alert_latency(db, limit),
    }


# ------------------------------------------------------------------ KB coverage (SEC-05)
# Columns of the report and the knowledge-base item types counted in each.
COVERAGE_GROUPS: dict[str, tuple[str, ...]] = {
    "capabilities": ("capability",),
    "case_studies": ("case_study",),
    "products": ("product",),
}


def kb_coverage(db: Session) -> dict[str, Any]:
    """Which active sectors have capabilities, case studies and products in the knowledge base."""
    rows = db.execute(
        select(EntitySector.sector_id, KBItem.type, func.count())
        .join(KBItem, KBItem.id == EntitySector.entity_id)
        .where(EntitySector.entity_type == "kb_item", KBItem.deleted_at.is_(None))
        .group_by(EntitySector.sector_id, KBItem.type)
    ).all()
    counts: dict[uuid.UUID, dict[str, int]] = {}
    for sector_id, item_type, n in rows:
        counts.setdefault(sector_id, {})[item_type] = n
    sectors = []
    for sector in sector_service.list_sectors(db, active_only=True):
        by_type = counts.get(sector.id, {})
        row = {
            name: sum(by_type.get(t, 0) for t in types) for name, types in COVERAGE_GROUPS.items()
        }
        warnings = []
        if not any(row.values()):
            warnings.append("No content: AI scores and drafts for this sector have nothing to use")
        elif not row["case_studies"]:
            warnings.append("No case study")
        sectors.append({"slug": sector.slug, "name": sector.name, **row, "warnings": warnings})
    return {"sectors": sectors, "with_warnings": sum(1 for s in sectors if s["warnings"])}
