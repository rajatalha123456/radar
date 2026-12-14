"""Pydantic output schemas for AI tasks (BRD Section 7, rule 6). One schema per task."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Sector and account-type values are slugs from the database lists given in the prompt
# (SEC-04, RW-09); code checks them against the lists, so the schema takes plain strings.
Slug = str


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TenderFilterOutput(_Strict):
    """`tender_filter`: is this tender IT / software work? (TR-05, first step)"""

    is_it_related: bool
    reason: str = Field(min_length=3, max_length=600)
    confidence: float = Field(ge=0, le=1)


class TenderContact(_Strict):
    person: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None


class TenderExtractOutput(_Strict):
    """`tender_extract`: structured tender fields (TR-04). Unknown values are null / empty."""

    procuring_agency: str | None = None
    title: str | None = None
    reference_no: str | None = None
    sector: Slug | None = Field(
        default=None, max_length=80, description="A sector slug from the list"
    )
    category: str | None = Field(default=None, max_length=200)
    publication_date: str | None = Field(default=None, description="YYYY-MM-DD")
    closing_datetime: str | None = Field(
        default=None, description="YYYY-MM-DDTHH:MM in Pakistan time"
    )
    bid_opening_datetime: str | None = Field(
        default=None, description="YYYY-MM-DDTHH:MM in Pakistan time"
    )
    tender_fee: float | None = Field(default=None, ge=0)
    bid_security: float | None = Field(default=None, ge=0)
    bid_security_note: str | None = Field(
        default=None,
        max_length=300,
        description="Wording when the bid security is a percentage or rule, not a fixed amount",
    )
    currency: Literal["PKR", "USD"] | None = None
    procurement_method: str | None = Field(default=None, max_length=200)
    eligibility_criteria: list[str] = Field(default_factory=list, max_length=40)
    required_documents: list[str] = Field(default_factory=list, max_length=60)
    contact: TenderContact | None = None
    location: str | None = Field(default=None, max_length=300)


class TenderScoreOutput(_Strict):
    """`tender_score`: relevance to NovuLabs against the knowledge base (TR-05, Section 7)."""

    score: int = Field(ge=0, le=100)
    is_it_related: bool
    category: str = Field(max_length=200)
    matched_capabilities: list[str] = Field(
        default_factory=list, description="Knowledge-base chunk ids used, e.g. kb:<id>:<n>"
    )
    reason: str = Field(min_length=3, max_length=1000)
    risks: list[str] = Field(default_factory=list, max_length=10)
    confidence: float = Field(ge=0, le=1)


class GoNoGoCriterion(_Strict):
    criterion: str = Field(max_length=500)
    status: Literal["met", "not_met", "unclear"]
    evidence: str = Field(default="", max_length=600)
    kb_ids: list[str] = Field(default_factory=list)


class TenderGoNoGoOutput(_Strict):
    """`tender_go_no_go`: eligibility check against company documents and case studies (TR-08)."""

    criteria: list[GoNoGoCriterion] = Field(default_factory=list, max_length=40)
    missing_documents: list[str] = Field(default_factory=list, max_length=40)
    suggestion: Literal["go", "no_go", "needs_more_information"]
    reason: str = Field(min_length=3, max_length=1000)
    confidence: float = Field(ge=0, le=1)


class RegDeadline(_Strict):
    date: str = Field(description="YYYY-MM-DD")
    description: str = Field(max_length=300)


class RegOffer(_Strict):
    kb_id: str = Field(description="Knowledge-base chunk id, e.g. kb:<id>:<n>")
    offer: str = Field(max_length=200)
    why: str = Field(default="", max_length=400)


class RegSummarizeOutput(_Strict):
    """`reg_summarize`: what a regulatory item changes and who it affects (RW-03, RW-09)."""

    summary: str = Field(min_length=10, max_length=2000)
    what_changed: list[str] = Field(default_factory=list, max_length=10)
    affected_account_types: list[Slug] = Field(default_factory=list, max_length=20)
    sectors: list[Slug] = Field(default_factory=list, max_length=6)
    deadlines: list[RegDeadline] = Field(default_factory=list, max_length=20)
    opportunity_score: int = Field(ge=0, le=100)
    reason: str = Field(min_length=3, max_length=1000)
    matching_offers: list[RegOffer] = Field(default_factory=list, max_length=8)
    advisory_email: str = Field(default="", max_length=4000)
    linkedin_post: str = Field(default="", max_length=3000)
    confidence: float = Field(ge=0, le=1)


class NextBestActionOutput(_Strict):
    """`next_best_action`: one recommended action for an account (AM-08)."""

    action: str = Field(min_length=3, max_length=300)
    reason: str = Field(min_length=3, max_length=800)
    channel: Literal["email", "call", "meeting", "event", "internal", "wait"]
    due_in_days: int = Field(ge=0, le=90)
    confidence: float = Field(ge=0, le=1)


class SignalScoreOutput(_Strict):
    """`signal_score`: is this a real buying signal from one company, and how good? (SG-04)"""

    is_signal: bool = Field(
        description="True only if the item is about one identifiable organisation that may "
        "need software now (hiring tech staff, growing, launching, struggling with systems)."
    )
    company: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=120)
    sector: Slug | None = None
    account_type: Slug | None = None
    likely_need: str = Field(default="", max_length=200)
    opportunity_score: int = Field(ge=0, le=100)
    reason: str = Field(min_length=3, max_length=1000)
    opening_line: str = Field(default="", max_length=600)
    matched_capabilities: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)


# ------------------------------------------------------------------ Architect Assist (Phase 3)
class Offer(_Strict):
    kb_id: str = Field(description="Knowledge-base excerpt id exactly as given, kb:<item>:<n>")
    offer: str = Field(max_length=200)
    why: str = Field(default="", max_length=400)


class AccountBriefOutput(_Strict):
    """`account_brief`: research brief for a new inquiry (AA-02)."""

    company_summary: str = Field(min_length=3, max_length=1500)
    sector: Slug | None = Field(default=None, max_length=80)
    account_type: Slug | None = Field(default=None, max_length=80)
    likely_needs: list[str] = Field(default_factory=list, max_length=8)
    matching_offers: list[Offer] = Field(default_factory=list, max_length=6)
    history_summary: str = Field(default="", max_length=800)
    questions_to_ask: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)


class Stakeholder(_Strict):
    name: str = Field(max_length=200)
    role: str = Field(default="", max_length=200)


class CallNotesOutput(_Strict):
    """`call_notes`: structured notes from a call transcript or pasted notes (AA-05)."""

    summary: str = Field(min_length=3, max_length=2000)
    pain_points: list[str] = Field(default_factory=list, max_length=15)
    scope: list[str] = Field(default_factory=list, max_length=20)
    integrations: list[str] = Field(default_factory=list, max_length=15)
    compliance_needs: list[str] = Field(default_factory=list, max_length=10)
    budget_signals: list[str] = Field(default_factory=list, max_length=10)
    timeline: str = Field(default="", max_length=500)
    stakeholders: list[Stakeholder] = Field(default_factory=list, max_length=15)
    open_questions: list[str] = Field(default_factory=list, max_length=15)
    next_steps: list[str] = Field(default_factory=list, max_length=10)


class WorkItem(_Strict):
    phase: str = Field(max_length=120)
    task: str = Field(max_length=300)
    role: str = Field(max_length=120, description="A role name exactly as in the rate card")
    hours: float = Field(ge=0, le=5000)


class TimelinePhase(_Strict):
    phase: str = Field(max_length=120)
    weeks: float = Field(ge=0, le=104)


class TeamMember(_Strict):
    role: str = Field(max_length=120)
    responsibility: str = Field(default="", max_length=300)


class ProposalDraftOutput(_Strict):
    """`proposal_draft`: proposal sections and a work breakdown (AA-06). Costs are computed by
    code from the rate card, never by the AI."""

    executive_summary: str = Field(min_length=3, max_length=3000)
    understanding_of_needs: str = Field(default="", max_length=3000)
    solution: str = Field(default="", max_length=4000)
    scope_and_deliverables: list[str] = Field(default_factory=list, max_length=30)
    work_breakdown: list[WorkItem] = Field(default_factory=list, max_length=60)
    timeline: list[TimelinePhase] = Field(default_factory=list, max_length=20)
    team: list[TeamMember] = Field(default_factory=list, max_length=15)
    assumptions: list[str] = Field(default_factory=list, max_length=25)
    commercials: str = Field(default="", max_length=2000)
    support_model: str = Field(default="", max_length=2000)
    kb_citations: list[str] = Field(default_factory=list, max_length=12)


class OutreachPersonalizeOutput(_Strict):
    """`outreach_personalize`: one opening line for a product e-mail (PL-04). The rest of the
    e-mail is the approved template, so the AI cannot change the offer or the terms."""

    first_line: str = Field(min_length=3, max_length=300)
    confidence: float = Field(ge=0, le=1)


ReplyCategory = Literal[
    "interested", "not_now", "wrong_person", "unsubscribe", "out_of_office", "other"
]


class ReplyClassifyOutput(_Strict):
    """`reply_classify`: category of a reply to an outreach e-mail (PL-05)."""

    category: ReplyCategory
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(default="", max_length=300)
    suggested_reply: str = Field(default="", max_length=1500)


class ContentDraftOutput(_Strict):
    """`content_draft`: a LinkedIn post, newsletter item or client advisory (CS-01)."""

    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=20, max_length=6000)
    hashtags: list[str] = Field(default_factory=list, max_length=8)
    call_to_action: str = Field(default="", max_length=300)
