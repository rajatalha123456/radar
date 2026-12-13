"""Signal AI step (SG-04). Every call goes through LLMService.

`signal_score` gets one signal, the linked account (if any), the sector and account-type lists
from the database and the top knowledge-base chunks. It says whether the item is a real buying
signal from one organisation, and if so scores it and suggests an opening line. Items that are
not signals are kept as `filtered_out` so they are not fetched and scored again.

Output is checked before it is stored: unknown slugs and cited KB ids that were not in the
prompt are dropped. Signals about confidential accounts are not sent to the AI (Section 7).
"""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.models.accounts import M9_SIGNAL_TYPES, Account, Signal
from app.models.core import Source
from app.services import kb_service, regulatory_ai, sector_service, signal_service

SIGNAL_CHARS = 4_000


def process_signal(db: Session, signal_id: uuid.UUID, llm: LLMService | None = None) -> str:
    signal = db.get(Signal, signal_id)
    if signal is None or signal.signal_type not in M9_SIGNAL_TYPES:
        return "deleted"
    account = db.get(Account, signal.account_id) if signal.account_id else None
    if account is not None and account.confidential:
        signal.ai_status = "needs_review"
        signal.ai_error = "Confidential account: not sent to the AI"
        db.commit()
        return signal.ai_status
    try:
        out = _score(db, signal, account, llm or LLMService(db))
    except AIUnavailable as exc:
        signal.ai_status, signal.ai_error = "ai_unavailable", str(exc)
        out = None
    except (QuotaWait, QuotaExhausted) as exc:
        signal.ai_status, signal.ai_error = "waiting_quota", str(exc)
        db.commit()
        raise
    db.commit()
    if out is not None:
        signal_service.after_ai(db, signal, out)
    return signal.ai_status


def _signal_text(signal: Signal) -> str:
    head = [f"Title: {signal.title}"]
    if signal.company_name:
        head.append(f"Company: {signal.company_name}")
    if signal.city:
        head.append(f"City: {signal.city}")
    if signal.published_at:
        head.append(f"Published: {signal.published_at.date().isoformat()}")
    return "\n".join(head) + "\n\n" + (signal.raw_text or "")[:SIGNAL_CHARS]


def _account_text(db: Session, account: Account | None) -> str:
    if account is None:
        return "(not linked yet)"
    sectors = ", ".join(sector_service.get_sectors(db, "account", account.id)) or "-"
    return f"{account.name} | city: {account.city or '-'} | sectors: {sectors}"


def _score(
    db: Session, signal: Signal, account: Account | None, llm: LLMService
) -> dict[str, Any] | None:
    sectors = sector_service.get_sectors(db, "signal", signal.id)
    primary = next((s for s in sectors if s != "other"), None)
    kb_text, allowed = regulatory_ai._kb_context(
        db, f"{signal.title} {signal.raw_text[:300]}"[:500], primary
    )
    source = db.get(Source, signal.source_id) if signal.source_id else None
    run = llm.run(
        "signal_score",
        {
            "signal_type": signal.signal_type,
            "source": source.name if source else "Added by hand",
            "account": _account_text(db, account),
            "sectors": sector_service.prompt_sector_list(db),
            "account_types": sector_service.prompt_account_type_list(db),
            "signal": _signal_text(signal),
            "kb": kb_text,
        },
        data_level="internal",  # KB excerpts are internal (Section 7)
        known_names=kb_service.known_names(db),
        entity_type="signal",
        entity_id=signal.id,
    )
    if run.status == "waiting_quota":
        assert run.retry_at is not None
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        signal.ai_status = "needs_review"
        signal.ai_error = (
            "signal_score: AI output failed validation; " + "; ".join(run.errors[-3:])
        )[:2000]
        return None
    return apply_output(db, signal, run.output, allowed)


def apply_output(
    db: Session, signal: Signal, out: dict[str, Any], allowed: set[str]
) -> dict[str, Any]:
    is_signal = bool(out.get("is_signal")) or signal.origin == "manual"  # a person chose it
    cited = out.get("matched_capabilities") or []
    signal.likely_need = (out.get("likely_need") or "")[:200] or None
    signal.opportunity_score = int(out["opportunity_score"])
    signal.score = signal.opportunity_score
    signal.reason = out.get("reason")
    signal.opening_line = out.get("opening_line") or None
    signal.city = signal.city or (out.get("city") or None)
    signal.ai_details = {
        "is_signal": bool(out.get("is_signal")),
        "company": out.get("company"),
        "account_type": out.get("account_type"),
        "matched_capabilities": [c for c in cited if c in allowed],
        "dropped_citations": [c for c in cited if c not in allowed],
        "confidence": out.get("confidence"),
    }
    sector = out.get("sector")
    if sector and not sector_service.has_user_tags(db, "signal", signal.id):
        sector_service.add_sectors(db, "signal", signal.id, [sector], "ai")
    signal.ai_status, signal.ai_error = "done" if is_signal else "filtered_out", None
    return {**out, "is_signal": is_signal}
