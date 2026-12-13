"""Regulatory AI step (RW-03, RW-05 drafts, RW-09). Every call goes through LLMService.

`reg_summarize` gets the notice text, the top knowledge-base chunks and the sector and
account-type lists from the database (RW-09), and returns a summary, affected account types,
deadlines, a 0-100 opportunity score, matching offers and, for high scores, advisory and
LinkedIn drafts in the same call (one request instead of three, Section 7 quota rules).

Output is checked before it is stored: unknown account-type and sector slugs are dropped,
cited KB ids not in the prompt are dropped, deadlines must be real dates. When the AI names no
valid account type, the source's own account types are used.
"""

import logging
import uuid
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.models.regulatory import RegulatoryItem
from app.services import kb_service, regulatory_service, sector_service, tender_service

log = logging.getLogger(__name__)

NOTICE_CHARS = 12_000
KB_CONTEXT_CHARS = 900
AI_FIELDS = ["summary", "affected_entity_types", "deadlines", "opportunity_score"]


def _kb_context(db: Session, query: str, sector: str | None) -> tuple[str, set[str]]:
    types = ["capability", "product", "case_study"]
    hits = kb_service.search(db, query, sector=sector, types=types).hits
    if sector and len(hits) < 3:
        hits = kb_service.search(db, query, types=types).hits
    lines = [f"[{h.chunk_id}] {h.title}\n{h.text[:KB_CONTEXT_CHARS]}" for h in hits]
    return "\n\n".join(lines) or "(no knowledge-base entries found)", {h.chunk_id for h in hits}


def _notice(item: RegulatoryItem) -> str:
    head = [f"Title: {item.title}", f"Reference: {item.ref_no or '-'}"]
    if item.published_at:
        head.append(f"Published: {item.published_at.date().isoformat()}")
    return "\n".join(head) + "\n\n" + (item.raw_text or "")[:NOTICE_CHARS]


def _deadlines(raw: list[dict[str, Any]]) -> list[dict[str, str]]:
    out = []
    for d in raw:
        try:
            day = date.fromisoformat(str(d.get("date"))[:10])
        except ValueError:
            continue
        out.append({"date": day.isoformat(), "description": str(d.get("description", ""))[:300]})
    return out


def process_item(db: Session, item_id: uuid.UUID, llm: LLMService | None = None) -> str:
    item = db.get(RegulatoryItem, item_id)
    if item is None or item.deleted_at is not None:
        return "deleted"
    try:
        llm = llm or LLMService(db)
        _summarize(db, item, llm)
    except AIUnavailable as exc:
        item.ai_status, item.ai_error = "ai_unavailable", str(exc)
    except (QuotaWait, QuotaExhausted) as exc:
        item.ai_status, item.ai_error = "waiting_quota", str(exc)
        db.commit()
        raise
    db.commit()
    if item.ai_status == "done":
        regulatory_service.after_ai(db, item)
    return item.ai_status


def _summarize(db: Session, item: RegulatoryItem, llm: LLMService) -> None:
    sectors = sector_service.get_sectors(db, "regulatory_item", item.id)
    primary = next((s for s in sectors if s != "other"), None)
    kb_text, allowed = _kb_context(db, f"{item.title} {item.raw_text[:400]}"[:500], primary)
    source_types = regulatory_service.source_account_types(db, item)
    run = llm.run(
        "reg_summarize",
        {
            "today": tender_service.today_pkt().isoformat(),
            "regulator": item.regulator,
            "source_types": ", ".join(source_types) or "(none given)",
            "account_types": sector_service.prompt_account_type_list(db),
            "sectors": sector_service.prompt_sector_list(db),
            "notice": _notice(item),
            "kb": kb_text,
        },
        data_level="internal",  # KB excerpts are internal (Section 7)
        known_names=kb_service.known_names(db),
        entity_type="regulatory_item",
        entity_id=item.id,
    )
    if run.status == "waiting_quota":
        assert run.retry_at is not None
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        item.ai_status = "needs_review"
        item.ai_error = (
            "reg_summarize: AI output failed validation; " + "; ".join(run.errors[-3:])
        )[:2000]
        return
    apply_output(db, item, run.output, allowed, source_types)


def apply_output(
    db: Session,
    item: RegulatoryItem,
    out: dict[str, Any],
    allowed: set[str],
    source_types: list[str],
) -> None:
    corrected = set(item.corrected_fields or [])
    types = regulatory_service.valid_account_types(db, out.get("affected_account_types") or [])
    dropped_types = [t for t in out.get("affected_account_types") or [] if t not in types]
    used_fallback = False
    if not types:
        types = regulatory_service.valid_account_types(db, source_types)
        used_fallback = bool(types)
    if "summary" not in corrected:
        item.summary = out["summary"]
    if "affected_entity_types" not in corrected:
        item.affected_entity_types = types
    if "deadlines" not in corrected:
        item.deadlines = _deadlines(out.get("deadlines") or [])
    if "opportunity_score" not in corrected:
        item.opportunity_score = int(out["opportunity_score"])
    offers = [o for o in out.get("matching_offers") or [] if o.get("kb_id") in allowed]
    item.matched_kb_ids = [o["kb_id"] for o in offers]
    item.ai_details = {
        "reason": out.get("reason"),
        "what_changed": out.get("what_changed") or [],
        "matching_offers": offers,
        "dropped_citations": [
            o.get("kb_id")
            for o in out.get("matching_offers") or []
            if o.get("kb_id") not in allowed
        ],
        "dropped_account_types": dropped_types,
        "account_types_from_source": used_fallback,
        "confidence": out.get("confidence"),
    }
    if out.get("advisory_email"):
        item.advisory_draft = item.advisory_draft or out["advisory_email"]
    if out.get("linkedin_post"):
        item.linkedin_draft = item.linkedin_draft or out["linkedin_post"]
    if not sector_service.has_user_tags(db, "regulatory_item", item.id):
        sector_service.add_sectors(db, "regulatory_item", item.id, out.get("sectors") or [], "ai")
    item.ai_fields = sorted(set(item.ai_fields or []) | set(AI_FIELDS))
    item.ai_status, item.ai_error = "done", None
