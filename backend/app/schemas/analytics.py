"""Analytics responses (AN-01). Money is a decimal string plus its currency (Section 10)."""

from pydantic import BaseModel


class PeriodOut(BaseModel):
    start: str
    end: str


class StageCount(BaseModel):
    stage: str
    count: int


class SourceCount(BaseModel):
    source: str
    found: int
    relevant: int


class WeekCount(BaseModel):
    week: str
    found: int
    relevant: int


class TenderMetrics(BaseModel):
    found: int
    relevant: int
    submitted: int
    won: int
    lost: int
    win_rate: float | None
    relevant_threshold: int
    by_stage: list[StageCount]
    by_source: list[SourceCount]
    by_week: list[WeekCount]


class Money(BaseModel):
    currency: str
    value: str


class StageValue(BaseModel):
    stage: str
    currency: str
    count: int
    value: str


class SourceValue(BaseModel):
    source: str
    currency: str
    count: int
    value: str


class PipelineMetrics(BaseModel):
    open_count: int
    open_value: list[Money]
    by_stage: list[StageValue]
    by_source: list[SourceValue]
    created: int
    won: int
    lost: int
    win_rate: float | None
    won_value: list[Money]


class ProposalMetrics(BaseModel):
    sent: int
    on_time: int
    late: int
    no_sla: int
    on_time_rate: float | None
    overdue_now: int


class BandCount(BaseModel):
    band: str
    count: int


class RegulatorCount(BaseModel):
    regulator: str
    count: int
    high: int


class RegulatoryMetrics(BaseModel):
    total: int
    by_score: list[BandCount]
    by_regulator: list[RegulatorCount]


class CategoryCount(BaseModel):
    category: str
    count: int


class Demos(BaseModel):
    booked: int
    held: int
    trial: int
    converted: int


class OutreachMetrics(BaseModel):
    sent: int
    simulated: int
    failed: int
    replies: int
    reply_rate: float | None
    interested: int
    bounces: int
    replies_by_category: list[CategoryCount]
    demos: Demos


class Overview(BaseModel):
    period: PeriodOut
    generated_at: str
    tenders: TenderMetrics
    pipeline: PipelineMetrics
    proposals: ProposalMetrics
    regulatory: RegulatoryMetrics
    outreach: OutreachMetrics


class TenderSection(BaseModel):
    period: PeriodOut
    tenders: TenderMetrics


class PipelineSection(BaseModel):
    period: PeriodOut
    pipeline: PipelineMetrics
    proposals: ProposalMetrics


class OutreachSection(BaseModel):
    period: PeriodOut
    outreach: OutreachMetrics


class DigestPreview(BaseModel):
    title: str
    body: str
    week: PeriodOut
