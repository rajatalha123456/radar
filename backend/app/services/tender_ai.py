"""Tender AI pipeline (TR-04, TR-05, TR-08). Every call goes through LLMService.

process_tender:
  1. Free keyword pre-filter (Section 7, rule 5): no IT keyword -> filtered_out, no AI call.
  2. `tender_filter`: is it IT / software work?
  3. `tender_extract` per ~3,000-token chunk of the text, merged (rule 10). AI values fill only
     fields the source did not provide, and are listed in `ai_fields` ("AI" badge).
  4. `tender_score` with the top 8 knowledge-base chunks (rule 9); cited ids are checked.
  5. Instant alert when the score reaches the threshold (TR-06).

Quota: QuotaWait / QuotaExhausted propagate so the Celery task re-queues itself, and the
tender shows `waiting_quota` ("waiting for AI quota", NFR-10).
"""

import json
import logging
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_service import AIRun, AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.models.kb import KBItem
from app.models.tenders import Tender
from app.services import kb_service, sector_service, tender_service
from app.services.chunking import chunk_text
from app.services.crawl_service import matches_it_keywords

log = logging.getLogger(__name__)
PKT = ZoneInfo("Asia/Karachi")

EXTRACT_CHUNK_CHARS = 12_000  # ~3,000 tokens
EXTRACT_OVERLAP_CHARS = 600
MAX_EXTRACT_CHUNKS = 4
FILTER_TEXT_CHARS = 2_500
SCORE_TEXT_CHARS = 6_000
KB_CONTEXT_CHARS = 900


class NeedsReview(Exception):
    pass


def _ok(run: AIRun, tender: Tender, step: str) -> dict[str, Any]:
    if run.status == "ok" and run.output is not None:
        return run.output
    if run.status == "waiting_quota":
        assert run.retry_at is not None
        raise QuotaExhausted(run.retry_at)
    raise NeedsReview(f"{step}: AI output failed validation; " + "; ".join(run.errors[-3:]))


def process_tender(db: Session, tender_id: uuid.UUID, llm: LLMService | None = None) -> str:
    tender = db.get(Tender, tender_id)
    if tender is None or tender.deleted_at is not None:
        return "deleted"
    screening_text = f"{tender.title}\n{tender.description or ''}\n{tender.raw_text}"
    if not matches_it_keywords(db, screening_text):
        tender.is_it_related = False
        tender.filter_reason = "No IT or software keyword in the tender text (free pre-filter)."
        tender.ai_status = "filtered_out"
        db.commit()
        return tender.ai_status
    try:
        llm = llm or LLMService(db)
        _run_pipeline(db, tender, llm)
    except AIUnavailable as exc:
        tender.ai_status, tender.ai_error = "ai_unavailable", str(exc)
    except (QuotaWait, QuotaExhausted) as exc:
        tender.ai_status, tender.ai_error = "waiting_quota", str(exc)
        db.commit()
        raise
    except NeedsReview as exc:
        tender.ai_status, tender.ai_error = "needs_review", str(exc)[:2000]
    db.commit()
    if tender.ai_status == "done":
        tender_service.link_account(db, tender)  # refresh the signal with the score
        db.commit()
        tender_service.maybe_alert(db, tender)
    return tender.ai_status


def _run_pipeline(db: Session, tender: Tender, llm: LLMService) -> None:
    filt = _ok(
        llm.run(
            "tender_filter",
            {
                "title": tender.title,
                "agency": tender.agency_name or "",
                "text": _filter_text(tender),
            },
            entity_type="tender",
            entity_id=tender.id,
        ),
        tender,
        "tender_filter",
    )
    tender.is_it_related = bool(filt["is_it_related"])
    tender.filter_reason = filt["reason"]
    if not tender.is_it_related:
        tender.score = 0
        tender.score_reason = filt["reason"]
        tender.ai_status, tender.ai_error = "done", None
        tender.ai_fields = sorted(set(tender.ai_fields or []) | {"is_it_related"})
        return

    _extract(db, tender, llm)
    tender_service.tag_keywords(db, tender)  # the AI may have filled the agency name
    _score(db, tender, llm)
    tender.ai_status, tender.ai_error = "done", None


def _filter_text(tender: Tender) -> str:
    parts = [tender.description or "", tender.category or "", tender.raw_text]
    return "\n".join(p for p in parts if p)[:FILTER_TEXT_CHARS]


def _known_fields(tender: Tender) -> str:
    known = {
        k: tender_service._jsonable(getattr(tender, k))
        for k in ("title", "agency_name", "reference_no", "closing_at", "published_at", "category")
        if getattr(tender, k)
    }
    return json.dumps(known, ensure_ascii=False)


def _extract(db: Session, tender: Tender, llm: LLMService) -> None:
    text = tender.raw_text or tender.description or tender.title
    chunks = chunk_text(text, EXTRACT_CHUNK_CHARS, EXTRACT_OVERLAP_CHARS)[:MAX_EXTRACT_CHUNKS]
    merged: dict[str, Any] = {}
    sectors = sector_service.prompt_sector_list(db)
    for chunk in chunks:
        out = _ok(
            llm.run(
                "tender_extract",
                {"sectors": sectors, "known": _known_fields(tender), "text": chunk},
                entity_type="tender",
                entity_id=tender.id,
            ),
            tender,
            "tender_extract",
        )
        merge_extract(merged, out)
    ai_set = apply_extract(tender, merged)
    if apply_sector(db, tender, merged.get("sector")):
        ai_set.append("sector")
    tender.ai_fields = sorted(set(tender.ai_fields or []) | set(ai_set))


def apply_sector(db: Session, tender: Tender, slug: str | None) -> bool:
    """SEC-04: the AI suggests a sector from the database list; people can correct it. A
    person's choice is never overwritten, and an unknown slug is ignored."""
    if not slug or "sector" in (tender.corrected_fields or []):
        return False
    if sector_service.has_user_tags(db, "tender", tender.id):
        return False
    slug = slug.strip().lower()
    added = sector_service.add_sectors(db, "tender", tender.id, [slug], "ai")
    # The keyword tagger may have found the same sector first: the AI still confirmed it.
    return bool(added) or slug in sector_service.get_sectors(db, "tender", tender.id)


def merge_extract(merged: dict[str, Any], out: dict[str, Any]) -> None:
    """First non-empty scalar wins; lists are unioned in order (rule 10)."""
    for key, value in out.items():
        if isinstance(value, list):
            seen = merged.setdefault(key, [])
            for v in value:
                if v and v not in seen:
                    seen.append(v)
        elif isinstance(value, dict):
            target = merged.setdefault(key, {})
            for k, v in value.items():
                if v and not target.get(k):
                    target[k] = v
        elif value not in (None, "") and merged.get(key) in (None, ""):
            merged[key] = value


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value[:16], fmt).replace(tzinfo=PKT)
        except ValueError:
            continue
    return None


def apply_extract(tender: Tender, out: dict[str, Any]) -> list[str]:
    """Fill empty tender fields from AI output; returns the field names set by AI."""
    mapping: dict[str, Any] = {
        "agency_name": out.get("procuring_agency"),
        "title": out.get("title"),
        "reference_no": out.get("reference_no"),
        "category": out.get("category"),
        "published_at": _parse_dt(out.get("publication_date")),
        "closing_at": _parse_dt(out.get("closing_datetime")),
        "opening_at": _parse_dt(out.get("bid_opening_datetime")),
        "tender_fee": _decimal(out.get("tender_fee")),
        "bid_security": _bid_security_amount(out),
        "bid_security_note": (out.get("bid_security_note") or "").strip()[:300] or None,
        "currency": out.get("currency"),
        "method": out.get("procurement_method"),
        "location": out.get("location"),
        "contact": {k: v for k, v in (out.get("contact") or {}).items() if v},
        "eligibility": out.get("eligibility_criteria") or [],
        "required_docs": out.get("required_documents") or [],
    }
    corrected = set(tender.corrected_fields or [])
    ai_set = []
    for key, value in mapping.items():
        if value in (None, "", [], {}) or key in corrected:
            continue
        current = getattr(tender, key)
        empty = current in (None, "", [], {}) or (key == "currency" and current == "PKR")
        if key == "title" and tender.title and not tender.title.lower().startswith("untitled"):
            empty = False
        if empty:
            setattr(tender, key, value)
            ai_set.append(key)
    return ai_set


def _bid_security_amount(out: dict[str, Any]) -> Decimal | None:
    """The amount, unless the security is a percentage: then the note carries it (TR-04)."""
    if "%" in (out.get("bid_security_note") or ""):
        return None
    return _decimal(out.get("bid_security"))


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except ArithmeticError:
        return None


def _kb_context(db: Session, query: str, sector: str | None) -> tuple[str, set[str]]:
    types = ["capability", "product", "case_study"]
    result = kb_service.search(db, query, sector=sector, types=types)
    hits = result.hits
    if sector and len(hits) < 3:
        hits = kb_service.search(db, query, types=types).hits
    lines = [f"[{h.chunk_id}] {h.title}\n{h.text[:KB_CONTEXT_CHARS]}" for h in hits]
    return "\n\n".join(lines) or "(no knowledge-base entries found)", {h.chunk_id for h in hits}


def _tender_summary(tender: Tender, sectors: list[str]) -> str:
    lines = [
        f"Title: {tender.title}",
        f"Agency: {tender.agency_name or '-'}",
        f"Sectors: {', '.join(sectors) or '-'}",
        f"Category: {tender.category or '-'}",
        f"Closing: {tender_service._fmt(tender.closing_at)}",
        f"Procurement method: {tender.method or '-'}",
    ]
    if tender.eligibility:
        lines.append("Eligibility: " + "; ".join(tender.eligibility[:20]))
    if tender.description:
        lines.append(f"Description: {tender.description}")
    lines.append("")
    lines.append(tender.raw_text[:SCORE_TEXT_CHARS])
    return "\n".join(lines)


def _score(db: Session, tender: Tender, llm: LLMService) -> None:
    query = " ".join(filter(None, [tender.title, tender.category, tender.description or ""]))
    sectors = sector_service.get_sectors(db, "tender", tender.id)
    primary = next((s for s in sectors if s != "other"), None)
    kb_text, allowed = _kb_context(db, query[:500], primary)
    out = _ok(
        llm.run(
            "tender_score",
            {
                "today": tender_service.today_pkt().isoformat(),
                "sectors": sector_service.prompt_sector_list(db),
                "tender": _tender_summary(tender, sectors),
                "kb": kb_text,
            },
            # KB excerpts are internal data: redact names, e-mails, phones, amounts (Section 7).
            data_level="internal",
            known_names=kb_service.known_names(db),
            entity_type="tender",
            entity_id=tender.id,
        ),
        tender,
        "tender_score",
    )
    cited = [c for c in out.get("matched_capabilities", []) if c in allowed]
    tender.score = int(out["score"])
    tender.is_it_related = bool(out["is_it_related"]) or tender.is_it_related
    tender.score_reason = out["reason"]
    tender.score_details = {
        "category": out.get("category"),
        "matched_capabilities": cited,
        "dropped_citations": [c for c in out.get("matched_capabilities", []) if c not in allowed],
        "risks": out.get("risks", []),
        "confidence": out.get("confidence"),
    }
    if not tender.category and out.get("category"):
        tender.category = out["category"]
        tender.ai_fields = sorted(set(tender.ai_fields or []) | {"category"})
    tender.ai_fields = sorted(set(tender.ai_fields or []) | {"score", "score_reason"})


# ------------------------------------------------------------------ Go/No-Go (TR-08)
def assess_go_no_go(db: Session, tender_id: uuid.UUID, llm: LLMService | None = None) -> str:
    tender = db.get(Tender, tender_id)
    if tender is None or tender.deleted_at is not None:
        return "deleted"
    closing = tender.closing_at.astimezone(PKT).date() if tender.closing_at else None
    docs = list(
        db.scalars(
            select(KBItem)
            .where(KBItem.type == "company_doc", KBItem.deleted_at.is_(None))
            .order_by(KBItem.title)
            .limit(60)
        )
    )
    expired = [d for d in docs if d.expiry_date and closing and d.expiry_date < closing]
    if not tender.eligibility and not tender.required_docs:
        tender.go_no_go = {
            "criteria": [],
            "missing_documents": [],
            "expiring_documents": [_doc_line(d) for d in expired],
            "suggestion": "needs_more_information",
            "reason": "No eligibility criteria or required documents were found in the tender "
            "text. Read the tender documents and add them, then run the check again.",
            "confidence": 0.0,
        }
        tender.go_no_go_status = "done"
        db.commit()
        return tender.go_no_go_status

    lines = [f"[kb:{d.id}:0] Company document: {_doc_line(d)}" for d in docs]
    query = " ".join((tender.eligibility or [])[:10]) or tender.title
    hits = kb_service.search(db, query[:500], types=["case_study", "capability"]).hits
    lines += [f"[{h.chunk_id}] {h.type.replace('_', ' ')}: {h.title}\n{h.text[:600]}" for h in hits]
    allowed = {f"kb:{d.id}:0" for d in docs} | {h.chunk_id for h in hits}
    try:
        llm = llm or LLMService(db)
        run = llm.run(
            "tender_go_no_go",
            {
                "closing": closing.isoformat() if closing else "unknown",
                "criteria": "\n".join(f"- {c}" for c in tender.eligibility) or "(none listed)",
                "required_docs": "\n".join(f"- {c}" for c in tender.required_docs)
                or "(none listed)",
                "kb": "\n\n".join(lines) or "(no company documents or case studies)",
            },
            data_level="internal",
            known_names=kb_service.known_names(db),
            entity_type="tender_go_no_go",
            entity_id=tender.id,
        )
        out = _ok(run, tender, "tender_go_no_go")
    except AIUnavailable as exc:
        tender.go_no_go_status, tender.ai_error = "ai_unavailable", str(exc)
        db.commit()
        return tender.go_no_go_status
    except (QuotaWait, QuotaExhausted):
        tender.go_no_go_status = "waiting_quota"
        db.commit()
        raise
    except NeedsReview as exc:
        tender.go_no_go_status, tender.ai_error = "needs_review", str(exc)[:2000]
        db.commit()
        return tender.go_no_go_status
    for c in out["criteria"]:
        c["kb_ids"] = [k for k in c.get("kb_ids", []) if k in allowed]
    out["expiring_documents"] = [_doc_line(d) for d in expired]
    tender.go_no_go = out
    tender.go_no_go_status = "done"
    db.commit()
    return tender.go_no_go_status


def _doc_line(doc: KBItem) -> str:
    parts = [doc.title]
    if doc.issue_date:
        parts.append(f"issued {doc.issue_date}")
    if doc.expiry_date:
        parts.append(f"expires {doc.expiry_date}")
    return ", ".join(parts)
