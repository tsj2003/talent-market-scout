"""Contracts shared by the graph, providers, API, and brief renderers."""

from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


class SkillObservation(Contract):
    posting_id: str = Field(min_length=1, max_length=240)
    skills: list[SkillMention] = Field(max_length=16)


class CountedName(Contract):
    name: str
    count: Count


class PayBand(Contract):
    currency: Currency
    period: Literal["year"] = "year"
    min: AnnualAmount
    p25: AnnualAmount
    median: AnnualAmount
    p75: AnnualAmount
    max: AnnualAmount
    observations: Count


class MarketMetrics(Contract):
    postings: Count
    matching_postings: Count
    posted_last_30: Count
    pay_disclosed: Count
    usable_pay: Count
    pay: PayBand | None
    employers: list[CountedName]
    skills: list[CountedName]


class Evidence(Contract):
    id: str
    title: str
    employer: str
    url: str
    location: str
    published_at: date | None


class Insight(Contract):
    key: Literal["demand", "compensation", "skills"]
    title: str
    finding: str
    confidence: Literal["High", "Medium", "Low"]
    evidence_count: Count
    posting_ids: list[str]


class Recommendations(Contract):
    job_title: str
    salary_band: PayBand | None
    lead_skills: list[str]


class Outlook(Contract):
    level: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str


class RunNotes(Contract):
    clarifications: list[Clarification]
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
