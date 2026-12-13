"""Warmth score 0-100 per account (AM-07), recalculated nightly.

    recency     40 points, falling to 0 over 90 days since the last interaction
    activity    up to 20 points: 4 per interaction in the last 90 days
    pipeline    up to 20 points: 10 per open opportunity
    signals     up to 20 points: 5 per signal in the last 30 days (tenders, regulations...)

Simple and explainable on purpose (D-88): the account page shows the four parts.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.models.accounts import OPEN_STAGES, Account, Interaction, Opportunity, Signal


def components(
    last_interaction: datetime | None,
    interactions_90d: int,
    open_opportunities: int,
    signals_30d: int,
    now: datetime,
) -> dict[str, int]:
    recency = 0
    if last_interaction is not None:
        days = max(0.0, (now - last_interaction).total_seconds() / 86400)
        recency = round(40 * max(0.0, 1 - days / 90))
    return {
        "recency": recency,
        "activity": min(20, 4 * interactions_90d),
        "pipeline": min(20, 10 * open_opportunities),
        "signals": min(20, 5 * signals_30d),
    }


def _counts(db: Session, ids: list[uuid.UUID], now: datetime) -> dict[str, dict[uuid.UUID, Any]]:
    last = dict(
        db.execute(
            select(Interaction.account_id, func.max(Interaction.occurred_at))
            .where(Interaction.account_id.in_(ids), Interaction.occurred_at <= now)
            .group_by(Interaction.account_id)
        ).all()
    )
    recent = dict(
        db.execute(
            select(Interaction.account_id, func.count())
            .where(
                Interaction.account_id.in_(ids),
                Interaction.occurred_at >= now - timedelta(days=90),
                Interaction.occurred_at <= now,
            )
            .group_by(Interaction.account_id)
        ).all()
    )
    opps = dict(
        db.execute(
            select(Opportunity.account_id, func.count())
            .where(
                Opportunity.account_id.in_(ids),
                Opportunity.deleted_at.is_(None),
                Opportunity.stage.in_(OPEN_STAGES),
            )
            .group_by(Opportunity.account_id)
        ).all()
    )
    signals: dict[Any, int] = dict(
        db.execute(
            select(Signal.account_id, func.count())
            .where(
                Signal.account_id.in_(ids),
                Signal.created_at >= now - timedelta(days=30),
                Signal.ai_status != "filtered_out",
            )
            .group_by(Signal.account_id)
        ).all()
    )
    return {"last": last, "recent": recent, "opps": opps, "signals": signals}


def breakdown(db: Session, account: Account, now: datetime | None = None) -> dict[str, int]:
    now = now or utcnow()
    c = _counts(db, [account.id], now)
    return components(
        c["last"].get(account.id),
        c["recent"].get(account.id, 0),
        c["opps"].get(account.id, 0),
        c["signals"].get(account.id, 0),
        now,
    )


def recalculate(db: Session, now: datetime | None = None, batch: int = 500) -> tuple[int, int]:
    """Nightly job: returns (accounts scored, scores changed)."""
    now = now or utcnow()
    ids = list(db.scalars(select(Account.id).where(Account.deleted_at.is_(None))))
    changed = 0
    for start in range(0, len(ids), batch):
        chunk = ids[start : start + batch]
        c = _counts(db, chunk, now)
        for account in db.scalars(select(Account).where(Account.id.in_(chunk))):
            parts = components(
                c["last"].get(account.id),
                c["recent"].get(account.id, 0),
                c["opps"].get(account.id, 0),
                c["signals"].get(account.id, 0),
                now,
            )
            score = sum(parts.values())
            if account.warmth_score != score:
                account.warmth_score = score
                changed += 1
        db.commit()
    return len(ids), changed
