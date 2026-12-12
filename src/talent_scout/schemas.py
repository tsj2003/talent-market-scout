"""Contracts shared by the graph, providers, API, and brief renderers."""

from collections import Counter
from collections.abc import Collection
from datetime import date, timedelta
from math import floor
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from .privacy import mask_text

WorkMode = Literal["any", "remote", "hybrid", "onsite"]
Workplace = Literal["remote", "hybrid", "onsite", "unknown"]
Period = Literal["hour", "day", "week", "month", "year"]
QuestionKey = Literal["role", "location"]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
PositiveAmount = Annotated[float, Field(gt=0, le=100_000_000, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
AnnualAmount = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class UserPreferences(Contract):
    currency: Currency | None = None


class HiringRequest(Contract):
    role: str = Field(default="", max_length=120)
    location: str = Field(default="", max_length=120)
    seniority: str = Field(default="", max_length=60)
    work_mode: WorkMode = "any"
    currency: Currency = "USD"

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class Question(Contract):
    key: QuestionKey
    prompt: str = Field(min_length=1, max_length=300)


class Clarification(Contract):
    question: Question
    answer: str = Field(max_length=120)


class Salary(Contract):
    minimum: PositiveAmount
    maximum: PositiveAmount
    currency: Currency
    period: Period
    tier: str = Field(default="", max_length=300, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_range(self) -> "Salary":
        if self.minimum > self.maximum:
            raise ValueError("salary minimum exceeds maximum")
        return self


class Posting(Contract):
    id: str = Field(min_length=1, max_length=240)
    title: str = Field(min_length=1, max_length=220)
    employer: str = Field(min_length=1, max_length=120)
    location: str = Field(min_length=1, max_length=400)
    workplace: Workplace = "unknown"
    published_at: date | None = None
    url: str = Field(min_length=8, max_length=1600)
    description: str = Field(default="", max_length=12_000)
    salaries: list[Salary] = Field(default_factory=list, max_length=30)
    board: str = Field(min_length=1, max_length=100)

    @field_validator("url")
    @classmethod
    def verify_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("evidence URL must be HTTPS")
        if any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value:
            raise ValueError("evidence URL contains invalid characters")
        return value


class SearchQuery(Contract):
    titles: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(min_length=1, max_length=8)
    location: str = Field(min_length=1, max_length=120)
    work_mode: WorkMode = "any"
    seniority: str = Field(default="", max_length=60)
    days: int = Field(ge=1, le=180)
    target: int = Field(ge=1, le=500)
    as_of: date


def _mask_edit(value: object) -> object:
    return mask_text(value) if isinstance(value, str) else value


_EditedTitle = Annotated[str, BeforeValidator(_mask_edit), Field(min_length=1, max_length=120)]


class PlanEdits(Contract):
    """Partial reviewer changes. The search date belongs to the original proposal."""

    titles: Annotated[list[_EditedTitle], Field(min_length=1, max_length=8)] | None = None
    location: _EditedTitle | None = None
    seniority: Annotated[str, BeforeValidator(_mask_edit), Field(max_length=60)] | None = None
    work_mode: WorkMode | None = None
    days: Annotated[int, Field(strict=True, ge=1, le=180)] | None = None
    target: Annotated[int, Field(strict=True, ge=1, le=500)] | None = None

    @model_validator(mode="after")
    def require_edits(self) -> "PlanEdits":
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Supply at least one edit and a value for each edited field.")
        return self


class PlanDecision(Contract):
    action: Literal["approve", "edit"]
    edits: PlanEdits | None = None

    @model_validator(mode="after")
    def match_action(self) -> "PlanDecision":
        if (self.action == "edit") != (self.edits is not None):
            raise ValueError("An edit decision requires edits. An approval accepts the proposal as supplied.")
        return self


class PlanApproval(Contract):
    action: Literal["approve", "edit"]
    proposed: SearchQuery
    approved: SearchQuery


class SourceIssue(Contract):
    board: str = Field(min_length=1, max_length=100)
    code: str = Field(min_length=1, max_length=80)


class SearchResult(Contract):
    source: str
    postings: list[Posting]
    boards: list[str]
    match_count: Count | None = None
    issues: list[SourceIssue] = Field(default_factory=list)


class SearchAttempt(Contract):
    attempt: int = Field(ge=1, le=3)
    query: SearchQuery
    source: str
    boards: list[str]
    matched: Count
    added: Count
    issues: list[SourceIssue] = Field(default_factory=list)
    choice: Literal["model", "fallback"]


class SkillMention(Contract):
    skill: str = Field(min_length=1, max_length=70)
    quote: str = Field(min_length=1, max_length=280)


class SkillEvidence(SkillMention):
    """An exact, bounded source excerpt for one counted skill."""

    quote: str = Field(
        min_length=5,
        max_length=280,
        description="Three to eight consecutive words copied verbatim from the posting, including the skill.",
    )

    @field_validator("quote")
    @classmethod
    def validate_source_window(cls, value: str) -> str:
        if not 3 <= len(value.split()) <= 8:
            raise ValueError("skill evidence requires three to eight consecutive source words")
        return value


class SkillObservation(Contract):
    posting_id: str = Field(min_length=1, max_length=240)
    skills: list[SkillMention] = Field(max_length=16)


class CountedName(Contract):
    name: str = Field(min_length=1)
    count: int = Field(ge=1)


class AnnualBasePay(Contract):
    """The annualized range used for this one posting's midpoint."""

    currency: Currency
    minimum: AnnualAmount
    maximum: AnnualAmount
    tier: str = Field(default="", max_length=300, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_range(self) -> "AnnualBasePay":
        if self.minimum > self.maximum:
            raise ValueError("annual base pay minimum exceeds maximum")
        return self


def _percentile(values: list[float], quantile: float) -> float:
    index = (len(values) - 1) * quantile
    lower = floor(index)
    upper = min(lower + 1, len(values) - 1)
    rounded = round(values[lower] + (values[upper] - values[lower]) * (index - lower), 2)
    return min(values[-1], max(values[0], rounded))


class PayBand(Contract):
    currency: Currency
    period: Literal["year"] = "year"
    min: AnnualAmount
    p25: AnnualAmount
    median: AnnualAmount
    p75: AnnualAmount
    max: AnnualAmount
    observations: int = Field(ge=1)

    @classmethod
    def from_sources(cls, currency: str, ranges: Collection[AnnualBasePay]) -> "PayBand | None":
        if not ranges:
            return None
        if any(band.currency != currency for band in ranges):
            raise ValueError("source pay must use the requested currency")
        values = sorted((band.minimum + band.maximum) / 2 for band in ranges)
        return cls(
            currency=currency,
            min=min(band.minimum for band in ranges),
            p25=_percentile(values, 0.25),
            median=_percentile(values, 0.50),
            p75=_percentile(values, 0.75),
            max=max(band.maximum for band in ranges),
            observations=len(values),
        )

    @model_validator(mode="after")
    def ordered_percentiles(self) -> "PayBand":
        if not self.min <= self.p25 <= self.median <= self.p75 <= self.max:
            raise ValueError("pay quantiles must be ordered within the reported minimum and maximum")
        return self


class MarketMetrics(Contract):
    postings: Count
    matching_postings: Count
    posted_last_30: Count
    pay_disclosed: Count
    usable_pay: Count
    pay: PayBand | None
    employers: list[CountedName]
    skills: list[CountedName]

    @model_validator(mode="after")
    def validate_counts(self) -> "MarketMetrics":
        if self.matching_postings < self.postings or not 0 <= self.posted_last_30 <= self.postings:
            raise ValueError("posting counts fall outside the matched or analyzed population")
        if not 0 <= self.usable_pay <= self.pay_disclosed <= self.postings:
            raise ValueError("salary coverage exceeds its source population")
        if self.usable_pay != (self.pay.observations if self.pay else 0):
            raise ValueError("the pay observation count differs from the comparable posting count")
        for ranking in (self.employers, self.skills):
            names = [item.name.casefold() for item in ranking]
            if len(set(names)) != len(names) or any(item.count > self.postings for item in ranking):
                raise ValueError("ranked counts must describe distinct names within the analyzed population")
        return self


class Evidence(Contract):
    id: str = Field(min_length=1, max_length=240)
    title: str
    employer: str
    url: str = Field(min_length=8, max_length=1600)
    location: str
    skill_evidence: list[SkillEvidence] | None = Field(default=None, exclude_if=lambda value: value is None)
    published_at: date | None
    annual_base_pay: AnnualBasePay | None = Field(default=None, exclude_if=lambda value: value is None)
    structured_pay_disclosed: bool | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("url")
    @classmethod
    def validate_source_url(cls, value: str) -> str:
        return Posting.verify_url(value)


class Insight(Contract):
    key: Literal["demand", "compensation", "skills"]
    title: str
    finding: str
    confidence: Literal["High", "Medium", "Low"]
    evidence_count: Count
    posting_ids: list[str]

    @model_validator(mode="after")
    def count_distinct_citations(self) -> "Insight":
        if self.evidence_count != len(self.posting_ids) or len(set(self.posting_ids)) != self.evidence_count:
            raise ValueError("evidence count must equal the number of distinct posting citations")
        return self


class Recommendations(Contract):
    job_title: str
    salary_band: PayBand | None
    lead_skills: list[str]


class Outlook(Contract):
    level: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str
    evidence_status: Literal["supported", "insufficient_evidence"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @property
    def display_label(self) -> str:
        return (
            "Insufficient posting evidence" if self.evidence_status == "insufficient_evidence" else self.level
        )

    @classmethod
    def insufficient(cls, postings: int, employers: int) -> "Outlook | None":
        if postings >= 10 and employers >= 2:
            return None
        return cls(
            level="Competitive",
            evidence_status="insufficient_evidence",
            reason=(
                f"The search retained {postings} matching posting{'s' if postings != 1 else ''} "
                f"from {employers} employer{'s' if employers != 1 else ''}. "
                "Grading hiring conditions requires at least 10 postings from two employers."
            ),
        )


class RunNotes(Contract):
    clarifications: list[Clarification]
    approval: PlanApproval | None = None
    postings_analyzed: Count
    assumptions: list[str]
    attempts: list[SearchAttempt]
    as_of: date


class MarketBrief(Contract):
    request: HiringRequest
    summary: str
    insights: list[Insight]
    recommendations: Recommendations
    outlook: Outlook
    metrics: MarketMetrics
    evidence: list[Evidence]
    run_notes: RunNotes

    @model_validator(mode="after")
    def reconcile_evidence(self) -> "MarketBrief":
        ids = {item.id for item in self.evidence}
        total = self.metrics.postings
        if len(ids) != len(self.evidence) or len(ids) != total or self.run_notes.postings_analyzed != total:
            raise ValueError("analyzed counts must match distinct evidence postings")
        by_key: dict[str, set[str]] = {insight.key: set(insight.posting_ids) for insight in self.insights}
        if len(self.insights) != 3 or set(by_key) != {"demand", "compensation", "skills"}:
            raise ValueError("a brief must contain one demand, compensation and skills insight")
        if by_key["demand"] != ids or any(cited - ids for cited in by_key.values()):
            raise ValueError(
                "every insight must cite real evidence and demand must cite all analyzed postings"
            )
        if len(by_key["compensation"]) != self.metrics.usable_pay:
            raise ValueError("compensation citations must match the comparable salary count")
        pay = self.metrics.pay
        if pay and pay.currency != self.request.currency:
            raise ValueError("comparable pay must use the requested currency")
        if self.recommendations.salary_band != (pay if self.metrics.usable_pay >= 5 else None):
            raise ValueError("the recommended salary band requires five comparable postings")
        if self.recommendations.lead_skills != [
            item.name for item in self.metrics.skills[:4] if item.count >= 2
        ]:
            raise ValueError("lead skills must come from repeated top-ranked posting evidence")
        as_of = self.run_notes.as_of
        window = as_of - timedelta(days=min(29, as_of.toordinal() - 1))
        recent = sum(p.published_at is not None and window <= p.published_at <= as_of for p in self.evidence)
        if recent != self.metrics.posted_last_30:
            raise ValueError("recent posting count differs from cited publication dates")
        if any(p.structured_pay_disclosed is not None for p in self.evidence):
            if any(
                p.structured_pay_disclosed is None or (p.annual_base_pay and not p.structured_pay_disclosed)
                for p in self.evidence
            ):
                raise ValueError("each source must indicate whether it disclosed structured base pay")
            if sum(p.structured_pay_disclosed is True for p in self.evidence) != self.metrics.pay_disclosed:
                raise ValueError("the pay disclosure count must agree with the source rows")
        has_skills = any(p.skill_evidence is not None for p in self.evidence)
        paid = {p.id: p.annual_base_pay for p in self.evidence if p.annual_base_pay is not None}
        if has_skills or paid:
            if paid.keys() != by_key["compensation"]:
                raise ValueError("compensation citations must identify the comparable source rows")
            if pay != PayBand.from_sources(self.request.currency, paid.values()):
                raise ValueError("pay statistics must equal the annual base-pay ranges in the cited postings")
        if has_skills:
            self._verify_source_details(by_key)
        return self

    def _verify_source_details(self, by_key: dict[str, set[str]]) -> None:
        counts: Counter[str] = Counter()
        skilled = set()
        for posting in self.evidence:
            if posting.skill_evidence is None:
                raise ValueError("per-post evidence must cover every analyzed posting")
            names = [item.skill for item in posting.skill_evidence]
            if len({name.casefold() for name in names}) != len(names):
                raise ValueError("count each skill at most once per posting")
            counts.update(names)
            if self.metrics.skills and self.metrics.skills[0].name in names:
                skilled.add(posting.id)
        if skilled != by_key["skills"]:
            raise ValueError("skill citations must identify their source rows")
        top = sorted(counts, key=lambda name: (-counts[name], name.casefold(), name))[:10]
        if [(name, counts[name]) for name in top] != [(r.name, r.count) for r in self.metrics.skills]:
            raise ValueError("skill frequencies must equal their per-post evidence")

    @model_validator(mode="after")
    def resolve_legacy_outlook(self) -> "MarketBrief":
        employers = len({" ".join(item.employer.casefold().split()) for item in self.evidence})
        abstention = Outlook.insufficient(self.metrics.postings, employers)
        if abstention is not None:
            if self.outlook.evidence_status == "supported":
                raise ValueError("a supported outlook requires at least ten postings and two employers")
            if self.outlook.evidence_status is None:
                self.outlook = abstention
        return self
