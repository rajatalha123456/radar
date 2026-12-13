"""Analytics (M8): dashboard metrics (AN-01) and the Monday digest to Directors (AN-02).

Counting rules (docs/DECISIONS.md, Phase 5):
- A period is a range of Pakistan dates, both ends included. Default: the last 90 days.
- Tenders are counted as a cohort: those *found* (created) in the period, and what has
  happened to them since. "Relevant" = IT-related and scored at or above the digest threshold.
  "Submitted" = reached submitted, won or lost. Win rate = won / (won + lost).
  Sample tenders (origin "sample") are left out everywhere.
- Pipeline value is the open opportunities *now*, by stage and by source, per currency: PKR
  and USD are never added together (no exchange rate is stored).
- Proposals: sent in the period, on time when sent by the SLA due time.
- Outreach: messages in the period. "Simulated" (OUTREACH_SENDING_ENABLED=false) is shown
  apart from "sent", so a dry run never looks like real email.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, case, func, literal_column, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError
from app.models.accounts import OPEN_STAGES, Opportunity, ProductLead, Signal
from app.models.assist import Inquiry, Proposal
from app.models.core import Source
from app.models.outreach import OutreachMessage
from app.models.regulatory import RegulatoryItem
from app.models.tenders import CLOSED_STAGES, TRACKED_STAGES, Tender
from app.services import notification_service, settings_service
from app.services.tender_service import PKT

DEFAULT_DAYS = 90
MAX_DAYS = 3 * 366
SUBMITTED_STAGES = ("submitted", "won", "lost")
DEMO_STAGES = ("booked", "held", "trial", "converted")
SCORE_BANDS = (("high", 70, 100), ("medium", 40, 69), ("low", 0, 39))
TOP_N = 5


@dataclass(frozen=True)
class Period:
    start: date  # Pakistan dates, both included
    end: date

    @property
    def start_utc(self) -> datetime:
        return datetime.combine(self.start, time.min, PKT)

    @property
    def end_utc(self) -> datetime:  # exclusive
        return datetime.combine(self.end + timedelta(days=1), time.min, PKT)

    def as_dict(self) -> dict[str, str]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}


def today_pkt(now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(PKT).date()


def make_period(
    start: date | None = None, end: date | None = None, now: datetime | None = None
) -> Period:
    end = end or today_pkt(now)
    start = start or end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end:
        raise AppError("The start date is after the end date", code="validation_error")
    if (end - start).days >= MAX_DAYS:
        raise AppError("A period can be at most 3 years", code="validation_error")
    return Period(start, end)


def _in(col: Any, period: Period) -> Any:
    return and_(col >= period.start_utc, col < period.end_utc)


def _count(db: Session, q: Select[Any]) -> int:
    return int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)


def _money(value: Decimal | None) -> str:
    return str((value or Decimal(0)).quantize(Decimal("0.01")))


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


# ------------------------------------------------------------------ tenders
def _tender_base() -> Select[Any]:
    return select(Tender.id).where(Tender.deleted_at.is_(None), Tender.origin != "sample")


def tenders(db: Session, period: Period) -> dict[str, Any]:
    threshold = int(settings_service.get(db, "thresholds")["tender_digest_score"])
    found = _tender_base().where(_in(Tender.created_at, period))
    relevant = found.where(Tender.is_it_related.is_(True), Tender.score >= threshold)
    n_found = _count(db, found)
    n_relevant = _count(db, relevant)
    n_submitted = _count(db, found.where(Tender.stage.in_(SUBMITTED_STAGES)))
    n_won = _count(db, found.where(Tender.stage == "won"))
    n_lost = _count(db, found.where(Tender.stage == "lost"))

    by_stage = dict(
        db.execute(
            select(Tender.stage, func.count())
            .where(Tender.deleted_at.is_(None), Tender.origin != "sample")
            .where(_in(Tender.created_at, period))
            .group_by(Tender.stage)
        ).all()
    )
    source_rows = db.execute(
        select(
            func.coalesce(Source.name, Tender.origin),
            func.count(),
            func.count().filter(Tender.is_it_related.is_(True), Tender.score >= threshold),
        )
        .select_from(Tender)
        .outerjoin(Source, Source.id == Tender.source_id)
        .where(Tender.deleted_at.is_(None), Tender.origin != "sample")
        .where(_in(Tender.created_at, period))
        .group_by(func.coalesce(Source.name, Tender.origin))
        .order_by(func.count().desc())
    ).all()
    return {
        "found": n_found,
        "relevant": n_relevant,
        "submitted": n_submitted,
        "won": n_won,
        "lost": n_lost,
        "win_rate": _rate(n_won, n_won + n_lost),
        "relevant_threshold": threshold,
        "by_stage": [{"stage": s, "count": int(by_stage.get(s, 0))} for s in _tender_stages()],
        "by_source": [
            {"source": name or "unknown", "found": int(n), "relevant": int(r)}
            for name, n, r in source_rows
        ],
        "by_week": _tenders_by_week(db, period, threshold),
    }


def _tender_stages() -> tuple[str, ...]:
    from app.models.tenders import STAGES

    return STAGES


def _tenders_by_week(db: Session, period: Period, threshold: int) -> list[dict[str, Any]]:
    """Found and relevant tenders per ISO week (Monday start, Pakistan time).

    Pakistan is a fixed UTC+5 with no daylight saving, so a fixed offset is used: some
    PostgreSQL builds (the embedded Windows one) ship without the named time-zone database.
    """
    local = func.timezone("UTC", Tender.created_at) + literal_column("interval '5 hours'")
    week = func.date_trunc("week", local)
    rows = db.execute(
        select(
            week,
            func.count(),
            func.count().filter(Tender.is_it_related.is_(True), Tender.score >= threshold),
        )
        .where(Tender.deleted_at.is_(None), Tender.origin != "sample")
        .where(_in(Tender.created_at, period))
        .group_by(literal_column("1"))
        .order_by(literal_column("1"))
    ).all()
    counts = {r[0].date(): (int(r[1]), int(r[2])) for r in rows}
    out = []
    monday = period.start - timedelta(days=period.start.weekday())
    while monday <= period.end:
        found, rel = counts.get(monday, (0, 0))
        out.append({"week": monday.isoformat(), "found": found, "relevant": rel})
        monday += timedelta(days=7)
    return out


# ------------------------------------------------------------------ pipeline
def pipeline(db: Session, period: Period) -> dict[str, Any]:
    is_open = and_(Opportunity.deleted_at.is_(None), Opportunity.stage.in_(OPEN_STAGES))
    by_stage: dict[tuple[str, str], list[Any]] = defaultdict(lambda: [0, Decimal(0)])
    by_source: dict[tuple[str, str], list[Any]] = defaultdict(lambda: [0, Decimal(0)])
    totals: dict[str, Decimal] = defaultdict(Decimal)
    rows = db.execute(
        select(
            Opportunity.stage,
            func.coalesce(Opportunity.source, "unknown"),
            Opportunity.currency,
            func.count(),
            func.coalesce(func.sum(Opportunity.value), 0),
        )
        .where(is_open)
        .group_by(Opportunity.stage, Opportunity.source, Opportunity.currency)
    ).all()
    for stage, source, currency, n, value in rows:
        for bucket, key in ((by_stage, (stage, currency)), (by_source, (source, currency))):
            bucket[key][0] += int(n)
            bucket[key][1] += Decimal(value)
        totals[currency] += Decimal(value)

    closed = and_(Opportunity.deleted_at.is_(None), _in(Opportunity.closed_at, period))
    won_rows = db.execute(
        select(Opportunity.currency, func.count(), func.coalesce(func.sum(Opportunity.value), 0))
        .where(closed, Opportunity.stage == "won")
        .group_by(Opportunity.currency)
    ).all()
    n_won = sum(int(r[1]) for r in won_rows)
    n_lost = _count(db, select(Opportunity.id).where(closed, Opportunity.stage == "lost"))
    created = _count(
        db,
        select(Opportunity.id).where(
            Opportunity.deleted_at.is_(None), _in(Opportunity.created_at, period)
        ),
    )
    stage_order = {s: i for i, s in enumerate(OPEN_STAGES)}
    return {
        "open_count": sum(v[0] for v in by_stage.values()),
        "open_value": [{"currency": c, "value": _money(v)} for c, v in sorted(totals.items())],
        "by_stage": [
            {"stage": s, "currency": c, "count": v[0], "value": _money(v[1])}
            for (s, c), v in sorted(
                by_stage.items(), key=lambda kv: (stage_order[kv[0][0]], kv[0][1])
            )
        ],
        "by_source": [
            {"source": s, "currency": c, "count": v[0], "value": _money(v[1])}
            for (s, c), v in sorted(by_source.items(), key=lambda kv: (-kv[1][1], kv[0]))
        ],
        "created": created,
        "won": n_won,
        "lost": n_lost,
        "win_rate": _rate(n_won, n_won + n_lost),
        "won_value": [{"currency": c, "value": _money(Decimal(v))} for c, _, v in won_rows],
    }


# ------------------------------------------------------------------ proposals
def proposals(db: Session, period: Period, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    sent = select(Proposal.id).where(_in(Proposal.sent_at, period))
    late_cond = (Proposal.sla_due_at.is_not(None)) & (Proposal.sent_at > Proposal.sla_due_at)
    n_sent = _count(db, sent)
    n_late = _count(db, sent.where(late_cond))
    n_no_sla = _count(db, sent.where(Proposal.sla_due_at.is_(None)))
    overdue = _count(
        db,
        select(Proposal.id).where(
            Proposal.sent_at.is_(None),
            Proposal.status.in_(("draft", "in_review", "approved")),
            Proposal.sla_due_at < now,
        ),
    )
    return {
        "sent": n_sent,
        "on_time": n_sent - n_late - n_no_sla,
        "late": n_late,
        "no_sla": n_no_sla,
        "on_time_rate": _rate(n_sent - n_late - n_no_sla, n_sent - n_no_sla),
        "overdue_now": overdue,
    }


# ------------------------------------------------------------------ regulatory
def regulatory(db: Session, period: Period) -> dict[str, Any]:
    score = RegulatoryItem.opportunity_score
    band = case(
        *[(score.between(lo, hi), name) for name, lo, hi in SCORE_BANDS],
        else_="unscored",
    )
    rows: dict[str, int] = {
        str(b): int(n)
        for b, n in db.execute(
            select(band, func.count())
            .where(RegulatoryItem.deleted_at.is_(None), _in(RegulatoryItem.created_at, period))
            .group_by(literal_column("1"))
        ).all()
    }
    by_regulator = db.execute(
        select(RegulatoryItem.regulator, func.count(), func.count().filter(score >= 70))
        .where(RegulatoryItem.deleted_at.is_(None), _in(RegulatoryItem.created_at, period))
        .group_by(RegulatoryItem.regulator)
        .order_by(func.count().desc())
    ).all()
    bands = [name for name, _, _ in SCORE_BANDS] + ["unscored"]
    return {
        "total": sum(int(v) for v in rows.values()),
        "by_score": [{"band": b, "count": int(rows.get(b, 0))} for b in bands],
        "by_regulator": [
            {"regulator": r, "count": int(n), "high": int(h)} for r, n, h in by_regulator
        ],
    }


# ------------------------------------------------------------------ outreach
def outreach(db: Session, period: Period) -> dict[str, Any]:
    out_rows = dict(
        db.execute(
            select(OutreachMessage.status, func.count())
            .where(OutreachMessage.direction == "out", _in(OutreachMessage.sent_at, period))
            .group_by(OutreachMessage.status)
        ).all()
    )
    replies = select(OutreachMessage.id).where(
        OutreachMessage.direction == "in",
        OutreachMessage.is_bounce.is_(False),
        _in(OutreachMessage.created_at, period),
    )
    n_replies = _count(db, replies)
    by_category: dict[str, int] = defaultdict(int)
    for category, n in db.execute(
        select(OutreachMessage.reply_category, func.count())
        .where(
            OutreachMessage.direction == "in",
            OutreachMessage.is_bounce.is_(False),
            _in(OutreachMessage.created_at, period),
        )
        .group_by(OutreachMessage.reply_category)
    ).all():
        by_category[category or "unclassified"] += int(n)
    bounces = _count(
        db,
        select(OutreachMessage.id).where(
            OutreachMessage.is_bounce.is_(True), _in(OutreachMessage.created_at, period)
        ),
    )
    sent = int(out_rows.get("sent", 0))
    simulated = int(out_rows.get("simulated", 0))
    return {
        "sent": sent,
        "simulated": simulated,
        "failed": int(out_rows.get("failed", 0)),
        "replies": n_replies,
        "reply_rate": _rate(n_replies, sent + simulated),
        "interested": int(by_category.get("interested", 0)),
        "bounces": bounces,
        "replies_by_category": [
            {"category": c, "count": int(n)}
            for c, n in sorted(by_category.items(), key=lambda kv: -kv[1])
        ],
        "demos": _demos(db, period),
    }


def _demos(db: Session, period: Period) -> dict[str, int]:
    """PL-07 demo steps reached in the period, from each lead's demo history."""
    counts = {s: 0 for s in DEMO_STAGES}
    histories = db.scalars(
        select(ProductLead.demo_history).where(ProductLead.demo_status != "none")
    )
    for history in histories:
        for entry in history or []:
            status = entry.get("status")
            try:
                at = datetime.fromisoformat(str(entry.get("at")))
            except ValueError:
                continue
            if status in counts and period.start_utc <= at < period.end_utc:
                counts[status] += 1
    return counts


# ------------------------------------------------------------------ overview
def overview(db: Session, period: Period, now: datetime | None = None) -> dict[str, Any]:
    return {
        "period": period.as_dict(),
        "generated_at": (now or utcnow()).isoformat(),
        "tenders": tenders(db, period),
        "pipeline": pipeline(db, period),
        "proposals": proposals(db, period, now),
        "regulatory": regulatory(db, period),
        "outreach": outreach(db, period),
    }


# ------------------------------------------------------------------ weekly digest (AN-02)
def last_week(now: datetime | None = None) -> Period:
    """Monday to Sunday of the week before the current one (Pakistan time)."""
    today = today_pkt(now)
    this_monday = today - timedelta(days=today.weekday())
    return Period(this_monday - timedelta(days=7), this_monday - timedelta(days=1))


def top_opportunities(db: Session, period: Period) -> dict[str, list[dict[str, Any]]]:
    t = db.scalars(
        select(Tender)
        .where(
            Tender.deleted_at.is_(None),
            Tender.origin != "sample",
            _in(Tender.created_at, period),
            Tender.score.is_not(None),
            Tender.stage.not_in(CLOSED_STAGES),
        )
        .order_by(Tender.score.desc(), Tender.closing_at)
        .limit(TOP_N)
    )
    s = db.scalars(
        select(Signal)
        .where(
            _in(Signal.created_at, period),
            Signal.opportunity_score.is_not(None),
            Signal.status != "dismissed",
        )
        .order_by(Signal.opportunity_score.desc())
        .limit(TOP_N)
    )
    r = db.scalars(
        select(RegulatoryItem)
        .where(
            RegulatoryItem.deleted_at.is_(None),
            _in(RegulatoryItem.created_at, period),
            RegulatoryItem.opportunity_score.is_not(None),
            RegulatoryItem.status != "dismissed",
        )
        .order_by(RegulatoryItem.opportunity_score.desc())
        .limit(TOP_N)
    )
    o = db.scalars(
        select(Opportunity)
        .where(Opportunity.deleted_at.is_(None), _in(Opportunity.created_at, period))
        .order_by(Opportunity.value.desc().nulls_last(), Opportunity.created_at.desc())
        .limit(TOP_N)
    )
    return {
        "tenders": [
            {
                "id": str(x.id),
                "title": x.title,
                "score": x.score,
                "agency": x.agency_name,
                "closing_at": x.closing_at.isoformat() if x.closing_at else None,
            }
            for x in t
        ],
        "signals": [
            {
                "id": str(x.id),
                "title": x.title or x.summary[:150],
                "score": x.opportunity_score,
                "company": x.company_name,
            }
            for x in s
        ],
        "regulatory": [
            {
                "id": str(x.id),
                "title": x.title,
                "score": x.opportunity_score,
                "regulator": x.regulator,
            }
            for x in r
        ],
        "opportunities": [
            {
                "id": str(x.id),
                "title": x.title,
                "stage": x.stage,
                "value": _money(x.value) if x.value is not None else None,
                "currency": x.currency,
            }
            for x in o
        ],
    }


def upcoming_deadlines(
    db: Session, now: datetime | None = None, days: int = 14
) -> list[dict[str, Any]]:
    now = now or utcnow()
    until = now + timedelta(days=days)
    out: list[dict[str, Any]] = []
    for t in db.scalars(
        select(Tender).where(
            Tender.deleted_at.is_(None),
            Tender.stage.in_(TRACKED_STAGES),
            Tender.closing_at >= now,
            Tender.closing_at < until,
        )
    ):
        out.append(
            {
                "kind": "tender",
                "id": str(t.id),
                "title": t.title,
                "due": t.closing_at.isoformat() if t.closing_at else None,
                "link": f"/tenders/{t.id}",
            }
        )
    for p in db.scalars(
        select(Proposal).where(
            Proposal.sent_at.is_(None),
            Proposal.status.in_(("draft", "in_review", "approved")),
            Proposal.sla_due_at >= now,
            Proposal.sla_due_at < until,
        )
    ):
        out.append(
            {
                "kind": "proposal",
                "id": str(p.id),
                "title": p.title,
                "due": p.sla_due_at.isoformat() if p.sla_due_at else None,
                "link": f"/pipeline/{p.opportunity_id}",
            }
        )
    start, end = now.astimezone(PKT).date(), until.astimezone(PKT).date()
    for item in db.scalars(
        select(RegulatoryItem).where(
            RegulatoryItem.deleted_at.is_(None),
            RegulatoryItem.status != "dismissed",
            func.jsonb_array_length(RegulatoryItem.deadlines) > 0,
        )
    ):
        for d in item.deadlines or []:
            try:
                day = date.fromisoformat(str(d.get("date")))
            except ValueError:
                continue
            if start <= day <= end:
                label = f"{item.regulator}: {d.get('description') or item.title}"
                out.append(
                    {
                        "kind": "regulatory",
                        "id": str(item.id),
                        "title": label[:300],
                        "due": datetime.combine(day, time(23, 59), PKT).isoformat(),
                        "link": f"/regulatory/{item.id}",
                    }
                )
    out.sort(key=lambda x: x["due"] or "")
    return out


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{round(value * 100)}%"


def _money_line(values: list[dict[str, str]]) -> str:
    return ", ".join(f"{v['currency']} {Decimal(v['value']):,.0f}" for v in values) or "0"


def digest_text(db: Session, now: datetime | None = None) -> tuple[str, str, Period]:
    now = now or utcnow()
    week = last_week(now)
    t = tenders(db, week)
    p = pipeline(db, week)
    pr = proposals(db, week, now)
    rg = regulatory(db, week)
    ou = outreach(db, week)
    new_signals = _count(db, select(Signal.id).where(_in(Signal.created_at, week)))
    inquiries = _count(db, select(Inquiry.id).where(_in(Inquiry.received_at, week)))
    top = top_opportunities(db, week)
    deadlines = upcoming_deadlines(db, now)
    high_reg = next(b["count"] for b in rg["by_score"] if b["band"] == "high")
    demos = ou["demos"]

    lines = [
        f"Week {week.start:%d %b} - {week.end:%d %b %Y} (Pakistan time)",
        "",
        "LAST WEEK IN NUMBERS",
        f"- Tenders found: {t['found']}; relevant (score {t['relevant_threshold']}+): "
        f"{t['relevant']}; submitted: {t['submitted']}; won: {t['won']}",
        f"- Opportunities created: {p['created']}; won: {p['won']} "
        f"({_money_line(p['won_value'])}); lost: {p['lost']}",
        f"- Open pipeline now: {p['open_count']} opportunities, {_money_line(p['open_value'])}",
        f"- Proposals sent: {pr['sent']} (on time {pr['on_time']}, late {pr['late']}); "
        f"overdue now: {pr['overdue_now']}",
        f"- Regulatory items: {rg['total']} ({high_reg} scored 70+)",
        f"- New signals: {new_signals}; new inquiries: {inquiries}",
        f"- Outreach: {ou['sent']} sent, {ou['simulated']} simulated, {ou['replies']} replies, "
        f"{ou['interested']} interested, {demos['booked']} demos booked, "
        f"{demos['held']} held",
        "",
        "TOP NEW OPPORTUNITIES",
    ]
    for x in top["tenders"]:
        lines.append(f"- Tender [{x['score']}] {x['title'][:140]} - {x['agency'] or '?'}")
    for x in top["signals"]:
        lines.append(f"- Signal [{x['score']}] {x['title'][:140]} - {x['company'] or '?'}")
    for x in top["regulatory"]:
        lines.append(f"- Regulatory [{x['score']}] {x['regulator']}: {x['title'][:140]}")
    for x in top["opportunities"]:
        value = f"{x['currency']} {Decimal(x['value']):,.0f}" if x["value"] else "no value"
        lines.append(f"- Opportunity {x['title'][:140]} ({x['stage']}, {value})")
    if not any(top.values()):
        lines.append("- None last week.")
    lines += ["", "DEADLINES IN THE NEXT 14 DAYS"]
    for d in deadlines[:25]:
        due = (
            datetime.fromisoformat(d["due"]).astimezone(PKT).strftime("%a %d %b")
            if d["due"]
            else "?"
        )
        lines.append(f"- {due}: {d['kind']} - {d['title'][:140]}")
    if len(deadlines) > 25:
        lines.append(f"- ... and {len(deadlines) - 25} more.")
    if not deadlines:
        lines.append("- None.")
    title = f"Weekly digest {week.start:%d %b} - {week.end:%d %b}"
    return title, "\n".join(lines), week


def send_weekly_digest(db: Session, now: datetime | None = None) -> tuple[int, int]:
    """AN-02: Monday 09:00 PKT digest to every active Director. Idempotent per week."""
    title, body, week = digest_text(db, now)
    directors = notification_service.users_with_roles(db, "director")
    sent = notification_service.notify_many(
        db,
        directors,
        event_type="weekly_digest",
        title=title,
        body=body,
        link="/analytics",
        dedupe_key=f"weekly_digest:{week.start.isoformat()}",
    )
    return len(directors), sent
