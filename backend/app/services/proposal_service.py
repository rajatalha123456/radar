"""Proposals (AA-06, AA-07) and the proposal SLA (AA-08).

- A proposal belongs to one opportunity and has numbered versions. The AI drafts a version
  from the call notes, the research brief and the knowledge base (`proposal_draft`); the
  effort estimate is always computed here from the rate card, never by the AI.
- An Architect submits a version; a Director approves it or returns it with comments. A
  submitted version is frozen: to change it, start a new version from it. Only a proposal
  whose current version is approved can be marked Sent (C6: nothing AI-written leaves
  NovuLabs without human approval).
- The SLA runs 5 business days from the discovery call (weekends and configured holidays
  excluded), with alerts on day 3 and day 4 and a breach flag after the due time.
"""

import uuid
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.core.db import utcnow
from app.core.errors import AppError, Forbidden, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Account, Opportunity
from app.models.assist import Inquiry, Meeting, Proposal, ProposalVersion
from app.models.core import StoredFile, User
from app.models.kb import RateCard
from app.services import (
    business_days,
    documents,
    file_service,
    kb_service,
    notification_service,
    pipeline_service,
    regulatory_ai,
    sector_service,
    settings_service,
)

OPEN_STATUSES = ("draft", "in_review", "approved")
EDITABLE_KEYS = (
    "executive_summary",
    "understanding_of_needs",
    "solution",
    "scope_and_deliverables",
    "work_breakdown",
    "timeline",
    "team",
    "assumptions",
    "commercials",
    "support_model",
)
LIST_KEYS = ("scope_and_deliverables", "work_breakdown", "timeline", "team", "assumptions")


def _enqueue_draft_default(version_id: uuid.UUID) -> None:
    from app.workers.tasks import proposal_draft

    proposal_draft.apply_async(args=[str(version_id)], queue="ai")


# Replaced in tests so the draft runs inline.
enqueue_draft: Callable[[uuid.UUID], None] = _enqueue_draft_default


def cfg(db: Session) -> dict[str, Any]:
    return settings_service.get(db, "architect_assist")


# ------------------------------------------------------------------ lookups
def get_proposal(db: Session, proposal_id: uuid.UUID) -> Proposal:
    proposal = db.get(Proposal, proposal_id)
    if proposal is None:
        raise NotFound("Proposal not found")
    return proposal


def for_opportunity(db: Session, opp_id: uuid.UUID) -> Proposal | None:
    return db.scalar(select(Proposal).where(Proposal.opportunity_id == opp_id))


def versions(db: Session, proposal: Proposal) -> list[ProposalVersion]:
    return list(
        db.scalars(
            select(ProposalVersion)
            .where(ProposalVersion.proposal_id == proposal.id)
            .order_by(ProposalVersion.version.desc())
        )
    )


def get_version(db: Session, proposal: Proposal, number: int | None = None) -> ProposalVersion:
    number = number or proposal.current_version
    version = db.scalar(
        select(ProposalVersion).where(
            ProposalVersion.proposal_id == proposal.id, ProposalVersion.version == number
        )
    )
    if version is None:
        raise NotFound("Proposal version not found")
    return version


def get_version_by_id(db: Session, version_id: uuid.UUID) -> ProposalVersion:
    version = db.get(ProposalVersion, version_id)
    if version is None:
        raise NotFound("Proposal version not found")
    return version


def _client_name(db: Session, opp: Opportunity) -> str:
    account = db.get(Account, opp.account_id) if opp.account_id else None
    return account.name if account else opp.title


# ------------------------------------------------------------------ create
def ensure_proposal(db: Session, opp: Opportunity, title: str | None = None) -> Proposal:
    proposal = for_opportunity(db, opp.id)
    if proposal is None:
        proposal = Proposal(
            opportunity_id=opp.id,
            title=(title or f"Proposal for {_client_name(db, opp)}")[:300],
            current_version=0,
            status="draft",
        )
        db.add(proposal)
        db.flush()
    elif title:
        proposal.title = title[:300]
    return proposal


def create_proposal(
    db: Session, opp: Opportunity, user: User, *, title: str | None = None, generate: bool = True
) -> Proposal:
    """POST /opportunities/{id}/proposals: the proposal and its first version."""
    proposal = ensure_proposal(db, opp, title)
    first = None
    if proposal.current_version == 0:
        first = new_version(db, proposal, user, generate=generate, commit=False)
    db.commit()
    if first is not None and generate:
        enqueue_draft(first.id)
    return proposal


def new_version(
    db: Session,
    proposal: Proposal,
    user: User,
    *,
    generate: bool = False,
    content: dict[str, Any] | None = None,
    commit: bool = True,
) -> ProposalVersion:
    """POST /proposals/{id}/versions: a new draft, either drafted by the AI or copied from the
    current version (with optional edits)."""
    if proposal.status in ("sent", "accepted", "rejected"):
        raise AppError("This proposal was already sent", code="proposal_closed", status_code=409)
    previous = get_version(db, proposal) if proposal.current_version else None
    if previous is not None and previous.status == "in_review":
        raise AppError(
            "The current version is waiting for approval", code="in_review", status_code=409
        )
    base = dict(previous.content) if previous is not None and not generate else {}
    version = ProposalVersion(
        proposal_id=proposal.id,
        version=proposal.current_version + 1,
        status="draft",
        content=_clean_content({**base, **(content or {})}),
        estimate={},
        ai_status="pending" if generate else "none",
        created_by=user.id,
    )
    version.estimate = estimate(db, version.content)
    db.add(version)
    proposal.current_version = version.version
    proposal.status = "draft"
    db.flush()
    if commit:
        db.commit()
        if generate:
            enqueue_draft(version.id)
    return version


def _clean_content(content: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in EDITABLE_KEYS:
        if key in content and content[key] is not None:
            out[key] = content[key]
        elif key in LIST_KEYS:
            out[key] = []
        else:
            out[key] = ""
    out["kb_citations"] = list(content.get("kb_citations") or [])
    return out


def update_content(
    db: Session, version: ProposalVersion, changes: dict[str, Any]
) -> ProposalVersion:
    if version.status != "draft":
        raise AppError(
            "Only a draft version can be edited. Start a new version to change it.",
            code="version_locked",
            status_code=409,
        )
    version.content = _clean_content({**version.content, **changes})
    version.estimate = estimate(db, version.content)
    db.commit()
    return version


# ------------------------------------------------------------------ estimate
def estimate(db: Session, content: dict[str, Any]) -> dict[str, Any]:
    """Hours per role from the work breakdown x rate card rate, in the configured currency.
    Roles that are not in the rate card are listed in `unknown_roles` with no amount."""
    currency = str(cfg(db).get("proposal_currency", "PKR")).upper()
    cards = {c.role.strip().lower(): c for c in db.scalars(select(RateCard))}
    hours: dict[str, Decimal] = {}
    names: dict[str, str] = {}
    for item in content.get("work_breakdown") or []:
        role = str(item.get("role", "")).strip()
        if not role:
            continue
        key = role.lower()
        names.setdefault(key, cards[key].role if key in cards else role)
        hours[key] = hours.get(key, Decimal(0)) + Decimal(str(item.get("hours") or 0))
    rows: list[dict[str, Any]] = []
    unknown: list[str] = []
    total = Decimal(0)
    for key, h in hours.items():
        card = cards.get(key)
        if card is None:
            unknown.append(names[key])
            rows.append({"role": names[key], "hours": float(h), "rate": None, "amount": None})
            continue
        rate = card.rate_usd if currency == "USD" else card.rate_pkr
        amount = (h * Decimal(rate)).quantize(Decimal("1"))
        total += amount
        rows.append(
            {"role": names[key], "hours": float(h), "rate": float(rate), "amount": float(amount)}
        )
    return {
        "currency": currency,
        "rows": rows,
        "total_hours": float(sum(hours.values(), Decimal(0))),
        "total": float(total),
        "unknown_roles": unknown,
    }


# ------------------------------------------------------------------ AI draft (AA-06)
def _notes_text(db: Session, opp: Opportunity) -> str:
    meetings = db.scalars(
        select(Meeting)
        .where(Meeting.opportunity_id == opp.id)
        .order_by(Meeting.held_at.asc().nulls_last(), Meeting.created_at.asc())
    )
    blocks = []
    for m in meetings:
        if m.notes:
            notes = {k: v for k, v in m.notes.items() if k != "edited"}
            blocks.append(f"{m.type} call notes: {notes}")
        elif m.pasted_notes:
            blocks.append(f"{m.type} call, architect's notes: {m.pasted_notes}")
    return "\n\n".join(blocks)[:30_000]


def _brief_text(db: Session, opp: Opportunity) -> str:
    inquiry = db.scalar(
        select(Inquiry)
        .where(Inquiry.opportunity_id == opp.id)
        .order_by(Inquiry.received_at.desc())
        .limit(1)
    )
    if inquiry is None:
        return ""
    parts = [f"Inquiry: {inquiry.message[:2000]}"]
    if inquiry.brief:
        keep = ("company_summary", "sector", "likely_needs", "questions_to_ask")
        parts.append(str({k: inquiry.brief.get(k) for k in keep}))
    return "\n".join(parts)


def generate(db: Session, version_id: uuid.UUID, llm: LLMService | None = None) -> str:
    version = db.get(ProposalVersion, version_id)
    if version is None:
        return "deleted"
    proposal = db.get(Proposal, version.proposal_id)
    opp = db.get(Opportunity, proposal.opportunity_id) if proposal else None
    if proposal is None or opp is None:
        return "deleted"
    if version.status != "draft":
        return version.status
    from app.services.meeting_service import is_confidential

    if is_confidential(db, opp):
        version.ai_status = "needs_review"
        version.ai_error = "Confidential account: the proposal is not drafted by AI (Section 7)."
        db.commit()
        return version.ai_status
    notes = _notes_text(db, opp)
    brief = _brief_text(db, opp)
    if not (notes or brief):
        version.ai_status = "failed"
        version.ai_error = "Add call notes (or an inquiry brief) before drafting a proposal."
        db.commit()
        return version.ai_status
    sectors = sector_service.get_sectors(db, "opportunity", opp.id)
    if opp.account_id and not sectors:
        sectors = sector_service.get_sectors(db, "account", opp.account_id)
    primary = next((s for s in sectors if s != "other"), None)
    kb_text, allowed = regulatory_ai._kb_context(db, f"{opp.title} {notes[:600]}", primary)
    roles = "\n".join(f"- {c.role}" for c in db.scalars(select(RateCard).order_by(RateCard.role)))
    llm = llm or LLMService(db)
    version.ai_status = "running"
    db.commit()
    try:
        run = llm.run(
            "proposal_draft",
            {
                "client": _client_name(db, opp),
                "opportunity": opp.title,
                "roles": roles or "- (no rate card yet)",
                "notes": notes or "(no call notes)",
                "brief": brief or "(no brief)",
                "kb": kb_text,
            },
            data_level="internal",
            known_names=kb_service.known_names(db),
            entity_type="proposal_version",
            entity_id=version.id,
        )
    except AIUnavailable as exc:
        version.ai_status, version.ai_error = "ai_unavailable", str(exc)
        db.commit()
        return version.ai_status
    except (QuotaWait, QuotaExhausted) as exc:
        version.ai_status, version.ai_error = "waiting_quota", str(exc)
        db.commit()
        raise
    if run.status == "waiting_quota":
        assert run.retry_at is not None
        version.ai_status = "waiting_quota"
        db.commit()
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        version.ai_status = "needs_review"
        version.ai_error = (
            "proposal_draft: AI output failed validation; " + "; ".join(run.errors[-3:])
        )[:2000]
        db.commit()
        return version.ai_status
    out = dict(run.output)
    cited = [c for c in out.get("kb_citations") or [] if c in allowed]
    out["kb_citations"] = cited
    version.content = _clean_content(out)
    version.estimate = estimate(db, version.content)
    version.ai_status, version.ai_error = "done", None
    db.commit()
    return version.ai_status


# ------------------------------------------------------------------ approval (AA-07)
def _directors(db: Session) -> list[User]:
    return notification_service.users_with_roles(db, "director")


def submit(db: Session, proposal: Proposal, user: User) -> ProposalVersion:
    version = get_version(db, proposal)
    if version.status != "draft":
        raise AppError(f"Version {version.version} is {version.status}", code="invalid_state")
    if version.ai_status in ("pending", "running"):
        raise AppError("The AI draft is still being written", code="ai_running", status_code=409)
    if not str(version.content.get("executive_summary") or "").strip():
        raise AppError("Write an executive summary before submitting", code="validation_error")
    version.status = "in_review"
    version.submitted_by, version.submitted_at = user.id, utcnow()
    version.review_comments = None
    proposal.status = "in_review"
    db.commit()
    notification_service.notify_many(
        db,
        _directors(db),
        event_type="proposal_review",
        title=f"Proposal for approval: {proposal.title} v{version.version}"[:300],
        body=f"Submitted by {user.name}.",
        link=f"/pipeline/{proposal.opportunity_id}",
        dedupe_key=f"proposal_review:{version.id}",
    )
    return version


def decide(
    db: Session, proposal: Proposal, user: User, *, approve: bool, comments: str | None
) -> ProposalVersion:
    if not has_permission(user.roles, Area.ARCHITECT_ASSIST, Level.A):
        raise Forbidden("Only a Director can approve or return a proposal")
    version = get_version(db, proposal)
    if version.status != "in_review":
        raise AppError("This version is not waiting for approval", code="invalid_state")
    if not approve and not (comments or "").strip():
        raise AppError("Say what needs to change", code="comments_required")
    version.status = "approved" if approve else "returned"
    version.approved_by, version.approved_at = user.id, utcnow()
    version.review_comments = (comments or "").strip() or None
    proposal.status = "approved" if approve else "draft"
    db.commit()
    submitter = db.get(User, version.submitted_by) if version.submitted_by else None
    if submitter is not None:
        verdict = "approved" if approve else "returned with comments"
        notification_service.notify(
            db,
            submitter,
            event_type="proposal_decision",
            title=f"Proposal {verdict}: {proposal.title} v{version.version}"[:300],
            body=version.review_comments or "",
            link=f"/pipeline/{proposal.opportunity_id}",
            dedupe_key=f"proposal_decision:{version.id}",
        )
    return version


def mark_sent(db: Session, proposal: Proposal, user: User) -> Proposal:
    version = get_version(db, proposal) if proposal.current_version else None
    if version is None or version.status != "approved":
        raise AppError(
            "Only an approved version can be marked Sent", code="not_approved", status_code=409
        )
    if proposal.status != "approved":
        raise AppError(f"The proposal is {proposal.status}", code="invalid_state")
    proposal.status = "sent"
    proposal.sent_at = utcnow()
    opp = pipeline_service.get_opportunity(db, proposal.opportunity_id)
    db.flush()
    pipeline_service.advance_stage(db, opp, "proposal", user)
    db.commit()
    return proposal


def set_outcome(db: Session, proposal: Proposal, outcome: str, user: User) -> Proposal:
    if outcome not in ("accepted", "rejected"):
        raise AppError("Outcome must be accepted or rejected", code="validation_error")
    if proposal.status not in ("sent", "accepted", "rejected"):
        raise AppError("Mark the proposal as sent first", code="invalid_state")
    proposal.status = outcome
    proposal.decided_at = utcnow()
    if outcome == "accepted":
        opp = pipeline_service.get_opportunity(db, proposal.opportunity_id)
        db.flush()
        pipeline_service.advance_stage(db, opp, "negotiation", user)
    db.commit()
    return proposal


# ------------------------------------------------------------------ export
def context(db: Session, proposal: Proposal, version: ProposalVersion) -> dict[str, Any]:
    opp = pipeline_service.get_opportunity(db, proposal.opportunity_id)
    c = version.content
    settings = cfg(db)
    company = settings_service.get(db, "company_profile")

    def section(heading: str, text: str = "", bullets: list[str] | None = None) -> dict[str, Any]:
        paragraphs = [p.strip() for p in str(text or "").split("\n") if p.strip()]
        return {"heading": heading, "paragraphs": paragraphs, "bullets": bullets or []}

    sections = [
        section("Executive summary", c.get("executive_summary", "")),
        section("Understanding of your needs", c.get("understanding_of_needs", "")),
        section("Proposed solution", c.get("solution", "")),
        section(
            "Scope and deliverables", bullets=[str(x) for x in c.get("scope_and_deliverables", [])]
        ),
        section(
            "Work breakdown",
            bullets=[
                f"{w.get('phase', '')}: {w.get('task', '')} ({w.get('role', '')}, "
                f"{w.get('hours', 0)} h)"
                for w in c.get("work_breakdown", [])
            ],
        ),
        section(
            "Timeline",
            bullets=[
                f"{t.get('phase', '')}: {t.get('weeks', 0)} weeks" for t in c.get("timeline", [])
            ],
        ),
        section(
            "Team",
            bullets=[
                f"{t.get('role', '')}"
                + (f": {t['responsibility']}" if t.get("responsibility") else "")
                for t in c.get("team", [])
            ],
        ),
        section("Assumptions", bullets=[str(x) for x in c.get("assumptions", [])]),
        section("Commercials", c.get("commercials", "")),
        section("Support model", c.get("support_model", "")),
    ]
    sections = [s for s in sections if s["paragraphs"] or s["bullets"]]
    est = version.estimate or estimate(db, c)

    def money(value: Any) -> str:
        return "" if value is None else f"{value:,.0f}"

    notes = ""
    if est.get("unknown_roles"):
        notes = "Not priced (not in the rate card): " + ", ".join(est["unknown_roles"])
    title = proposal.title
    if version.status != "approved":
        title += " (DRAFT, not approved)"
    return {
        "title": title,
        "client_name": _client_name(db, opp),
        "company_name": company.get("name", "NovuLabs"),
        "version": version.version,
        "date": utcnow().astimezone(business_days.PKT).strftime("%d %B %Y"),
        "validity_days": settings.get("proposal_validity_days", 30),
        "sections": sections,
        "estimate": {
            "rows": [
                {
                    "role": r["role"],
                    "hours": f"{r['hours']:g}",
                    "rate": money(r["rate"]),
                    "amount": money(r["amount"]),
                }
                for r in est.get("rows", [])
            ],
            "currency": est.get("currency", "PKR"),
            "total": money(est.get("total", 0)),
            "notes": notes,
        },
    }


def export(db: Session, proposal: Proposal, fmt: str, number: int | None = None) -> StoredFile:
    """POST /proposals/{id}/export?format=docx|pdf from the NovuLabs template."""
    if fmt not in ("docx", "pdf"):
        raise AppError("format must be docx or pdf", code="validation_error")
    version = get_version(db, proposal, number)
    ctx = context(db, proposal, version)
    docx = documents.render(documents.template_bytes(db, "proposal"), ctx)
    base = f"{proposal.title} v{version.version}"
    if fmt == "docx":
        stored = documents.save_docx(db, docx, f"{base}.docx")
        version.docx_file_id = stored.id
    else:
        pdf, _how = documents.proposal_pdf(docx, ctx)
        stored = file_service.save_generated(db, pdf, f"{base}.pdf", "application/pdf")
        version.pdf_file_id = stored.id
    db.commit()
    return stored


# ------------------------------------------------------------------ SLA (AA-08)
def start_sla(db: Session, opp: Opportunity, held_at: datetime) -> Proposal:
    """Starts the clock at the first discovery call; later calls do not restart it."""
    proposal = ensure_proposal(db, opp)
    if proposal.sla_start_at is None and proposal.sent_at is None:
        days = int(cfg(db).get("sla_business_days", 5))
        cal = business_days.calendar(db)
        proposal.sla_start_at = held_at
        proposal.sla_due_at = cal.add(held_at, days)
    return proposal


def sla_state(db: Session, proposal: Proposal, now: datetime | None = None) -> dict[str, Any]:
    if proposal.sla_start_at is None or proposal.sla_due_at is None:
        return {"running": False}
    now = now or utcnow()
    cal = business_days.calendar(db)
    days = int(cfg(db).get("sla_business_days", 5))
    stop = proposal.sent_at or now
    elapsed = cal.elapsed(proposal.sla_start_at, stop)
    return {
        "running": proposal.sent_at is None and proposal.status in OPEN_STATUSES,
        "start_at": proposal.sla_start_at,
        "due_at": proposal.sla_due_at,
        "business_days": days,
        "day": elapsed,
        "days_left": max(0, days - elapsed),
        "breached": proposal.sla_breached
        or (proposal.sent_at is not None and proposal.sent_at > proposal.sla_due_at),
        "met": proposal.sent_at is not None and proposal.sent_at <= proposal.sla_due_at,
        "alerts": proposal.sla_alerts,
    }


def check_sla(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Hourly job: day-3 and day-4 alerts, then the breach flag, to the opportunity owner
    (the architect) and the Directors. Each alert is sent once."""
    now = now or utcnow()
    settings = cfg(db)
    alert_days = sorted(int(d) for d in settings.get("sla_alert_days", [3, 4]))
    cal = business_days.calendar(db)
    alerts = breaches = 0
    open_proposals = db.scalars(
        select(Proposal).where(
            Proposal.sla_start_at.is_not(None),
            Proposal.sent_at.is_(None),
            Proposal.status.in_(OPEN_STATUSES),
        )
    )
    for proposal in open_proposals:
        assert proposal.sla_start_at is not None and proposal.sla_due_at is not None
        opp = db.get(Opportunity, proposal.opportunity_id)
        if opp is None or opp.deleted_at is not None or opp.stage in ("won", "lost"):
            continue
        owner = db.get(User, opp.owner_id) if opp.owner_id else None
        people = ([owner] if owner else []) + _directors(db)
        elapsed = cal.elapsed(proposal.sla_start_at, now)
        due = proposal.sla_due_at.astimezone(business_days.PKT).strftime("%a %d %b %H:%M")
        for day in alert_days:
            if elapsed >= day and day not in (proposal.sla_alerts or []):
                proposal.sla_alerts = [*(proposal.sla_alerts or []), day]
                alerts += 1
                notification_service.notify_many(
                    db,
                    people,
                    event_type="proposal_sla",
                    title=f"Proposal SLA day {day}: {proposal.title}"[:300],
                    body=f"Due {due} PKT (business day {elapsed} of "
                    f"{settings.get('sla_business_days', 5)}).",
                    link=f"/pipeline/{opp.id}",
                    dedupe_key=f"proposal_sla:{proposal.id}:{day}",
                )
        if now > proposal.sla_due_at and not proposal.sla_breached:
            proposal.sla_breached = True
            breaches += 1
            notification_service.notify_many(
                db,
                people,
                event_type="proposal_sla",
                title=f"Proposal SLA breached: {proposal.title}"[:300],
                body=f"It was due {due} PKT and has not been sent.",
                link=f"/pipeline/{opp.id}",
                dedupe_key=f"proposal_sla:{proposal.id}:breach",
            )
        db.commit()
    return {"alerts": alerts, "breaches": breaches}


def overview(db: Session) -> dict[str, int]:
    counts = dict(db.execute(select(Proposal.status, func.count()).group_by(Proposal.status)).all())
    return {str(k): int(v) for k, v in counts.items()}
