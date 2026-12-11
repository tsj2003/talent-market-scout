"""Verify reproducible arithmetic and claim-level evidence in briefs."""

from datetime import date

import pytest
from pydantic import ValidationError

from talent_scout.analysis import create_brief, pay_statistics, skills_by_post
from talent_scout.privacy import mask_text
from talent_scout.render import brief_markdown
from talent_scout.schemas import (
    HiringRequest,
    Posting,
    Salary,
    SearchAttempt,
    SearchQuery,
    SkillMention,
    SkillObservation,
)

TODAY = date(2026, 12, 12)


def post(index: int, *salaries: Salary) -> Posting:
    return Posting(
        id=str(index),
        title="Data Engineer",
        employer="Example",
        location="Delhi",
        board="test",
        published_at=TODAY,
        url=f"https://example.test/job/{index}",
        description="Build Postgres and PostgreSQL workflows. Experience with Spark Streaming is required.",
        salaries=list(salaries),
    )


def test_annual_pay_disclosure_and_quantiles() -> None:
    hourly = Salary(minimum=40, maximum=60, currency="USD", period="hour")
    annual = Salary(minimum=120_000, maximum=160_000, currency="USD", period="year")
    foreign = Salary(minimum=700_000, maximum=900_000, currency="INR", period="year")
    monthly = Salary(minimum=10_000, maximum=12_000, currency="USD", period="month")
    postings = [post(1, hourly), post(2, annual), post(3, foreign), post(4, monthly), post(5)]
    band, ids = pay_statistics(postings, "USD")
    assert band is not None
    assert band.min == 83_200
    assert band.p25 == 118_000
    assert band.median == 132_000
    assert band.p75 == 136_000
    assert band.max == 160_000
    assert ids == ["1", "2", "4"]
    attempt = SearchAttempt(
        attempt=1,
        matched=5,
        added=5,
        source="test",
        boards=["test"],
        choice="model",
        query=SearchQuery(titles=["Data Engineer"], location="Delhi", days=30, target=30, as_of=TODAY),
    )
    brief = create_brief(
        HiringRequest(role="Data Engineer", location="Delhi"), postings, [attempt], [], [], []
    )
    assert brief.metrics.posted_last_30 == 5
    assert brief.metrics.pay_disclosed == 4
    assert brief.metrics.usable_pay == 3
    assert brief.recommendations.salary_band is None
    assert brief.insights[1].posting_ids == ids
    assert "4 of 5 postings (80%)" in brief_markdown(brief)
    assert "https://example.test/job/1" in brief_markdown(brief)


def test_only_grounded_skills_and_once_per_post() -> None:
    records = [post(1), post(2)]
    observations = [
        SkillObservation(
            posting_id="1",
            skills=[
                SkillMention(skill="Postgres", quote="Build Postgres and PostgreSQL workflows."),
                SkillMention(skill="Spark Streaming", quote="Experience with Spark Streaming is required."),
                SkillMention(skill="Rust", quote="Experience with Spark Streaming is required."),
                SkillMention(skill="Java", quote="Must know Java."),
            ],
        ),
        SkillObservation(
            posting_id="made-up",
            skills=[
                SkillMention(skill="Spark Streaming", quote="Experience with Spark Streaming is required."),
            ],
        ),
    ]
    assert skills_by_post(records, observations) == {
        "1": {"PostgreSQL", "Spark Streaming"},
        "2": {"PostgreSQL"},
    }


def test_empty_scope_and_invalid_pay() -> None:
    brief = create_brief(HiringRequest(role="Data Engineer", location="Delhi"), [], [], [], [], [])
    assert all(insight.evidence_count == 0 and insight.confidence == "Low" for insight in brief.insights)
    assert brief.metrics.pay is None and brief.recommendations.salary_band is None
    assert "zero matching postings" in brief_markdown(brief)
    with pytest.raises(ValidationError):
        Salary(minimum=55, maximum=50, currency="USD", period="hour")
    with pytest.raises(ValidationError):
        Salary(minimum=float("nan"), maximum=50, currency="USD", period="hour")


def test_sensitive_patterns_and_nonmatches() -> None:
    source = "dev@example.test ABCDE1234F 2345 6789 0123 +91 98765 43210 and (415) 555-2671"
    assert mask_text(source).count("[redacted]") == 5
    assert mask_text("Example role in CA, annual USD 150,000, reference ABC123") == (
        "Example role in CA, annual USD 150,000, reference ABC123"
    )


def test_skill_dictionary_excludes_clear_negations() -> None:
    record = post(42).model_copy(
        update={
            "description": "Python is not required. No experience with Rust required. Knowledge of PostgreSQL."
        }
    )
    assert skills_by_post([record], []) == {"42": {"PostgreSQL"}}
