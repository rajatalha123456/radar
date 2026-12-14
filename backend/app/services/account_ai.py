"""Next best action per account (AM-08). Runs through LLMService like every AI task.

The prompt gets the account's type, sectors, warmth, open opportunities, open tasks and the
latest timeline entries. Contact names are redacted (Redactor with known names); a confidential
account is sent with data level "confidential", which only no-training providers may receive
(Section 7, C1), so with the free tiers it shows "AI not available" instead.
The result is stored on the account as JSON text with the time it was made.
"""

import json
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted
from app.ai.rate_limiter import next_quota_reset
from app.core.db import utcnow
from app.core.errors import AppError
from app.models.accounts import Account, Opportunity
from app.models.core import AIResult
from app.services import account_service, contact_service, tender_service

HISTORY_ITEMS = 25


def _enqueue_default(account_id: uuid.UUID) -> None:
    from app.workers.tasks import suggest_next_action

    suggest_next_action.apply_async(args=[str(account_id)], queue="ai")


# Replaced in tests so the suggestion runs inline.
enqueue: Callable[[uuid.UUID], None] = _enqueue_default


def _account_text(db: Session, account: Account) -> str:
    account_service.decorate(db, [account])
    opps = list(
        db.scalars(
            select(Opportunity).where(
                Opportunity.account_id == account.id,
                Opportunity.deleted_at.is_(None),
                Opportunity.stage.not_in(("won", "lost")),
            )
        )
    )
    tasks = account_service.open_tasks(db, account)
    lines = [
        f"Name: {account.name}",
        f"Type: {account.type_name}",  # type: ignore[attr-defined]
        f"Sectors: {', '.join(account.sectors) or '-'}",  # type: ignore[attr-defined]
        f"Status: {account.status}; tier: {account.tier or '-'}; warmth: {account.warmth_score}",
        f"Regulator: {account.regulator or '-'}; city: {account.city or '-'}",
        "Open opportunities: "
        + (
            "; ".join(f"{o.title} ({o.stage}, {o.currency} {o.value or '-'})" for o in opps)
            or "none"
        ),
        "Open tasks: "
        + (
            "; ".join(
                f"{t.title} (due {t.due_at:%Y-%m-%d})" if t.due_at else t.title for t in tasks
            )
            or "none"
        ),
    ]
    return "\n".join(lines)


def _history_text(db: Session, account: Account) -> str:
    rows = account_service.timeline(db, account, limit=HISTORY_ITEMS)
    lines = []
    for r in rows:
        who = f" with {r['contact_name']}" if r.get("contact_name") else ""
        body = (r.get("body") or "").replace("\n", " ")[:300]
        lines.append(
            f"{r['occurred_at']:%Y-%m-%d} {r['kind']}/{r['type']}{who}: {r['title']}"
            + (f" — {body}" if body and body != r["title"] else "")
        )
    return "\n".join(lines) or "(no history yet)"


def suggest(db: Session, account_id: uuid.UUID, llm: LLMService | None = None) -> dict[str, Any]:
    account = db.get(Account, account_id)
    if account is None or account.deleted_at is not None:
        raise AppError("Account not found", code="not_found", status_code=404)
    llm = llm or LLMService(db)
    run = llm.run(
        "next_best_action",
        {
            "today": tender_service.today_pkt().isoformat(),
            "account": _account_text(db, account),
            "history": _history_text(db, account),
        },
        data_level="confidential" if account.confidential else "internal",
        known_names=contact_service.known_names(db),
        entity_type="account",
        entity_id=account.id,
        use_cache=False,
    )
    if run.status == "waiting_quota":
        assert run.retry_at is not None
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        raise AppError(
            "The AI answer could not be used; try again later.", code="ai_invalid", status_code=502
        )
    account.next_best_action = json.dumps(run.output, ensure_ascii=False)
    account.next_best_action_at = utcnow()
    db.commit()
    return run.output


def last_problem(db: Session, account: Account) -> dict[str, Any] | None:
    """The latest suggestion run that failed or waits for quota, if it is newer than the stored
    suggestion, so the account page can say why no suggestion came (AM-08)."""
    row = db.scalar(
        select(AIResult)
        .where(
            AIResult.task_id == "next_best_action",
            AIResult.entity_type == "account",
            AIResult.entity_id == account.id,
        )
        .order_by(AIResult.created_at.desc())
        .limit(1)
    )
    if row is None or row.status == "ok":
        return None
    if account.next_best_action_at and row.created_at <= account.next_best_action_at:
        return None
    error = row.error or ""
    if row.status == "waiting_quota":
        # The worker re-queues the job for after the daily quota reset (Section 7, rule 3).
        until = next_quota_reset(row.created_at).isoformat()
        error = f"Re-queued until {until}. " + error
    return {"status": row.status, "error": error.strip() or None, "at": row.created_at}


def stored(account: Account) -> dict[str, Any] | None:
    if not account.next_best_action:
        return None
    try:
        data = json.loads(account.next_best_action)
    except ValueError:
        return {"action": account.next_best_action}
    return data if isinstance(data, dict) else None


__all__ = ["AIUnavailable", "last_problem", "stored", "suggest"]
