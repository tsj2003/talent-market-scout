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
    assert [p.structured_pay_disclosed for p in brief.evidence] == [True, True, True, True, False]
    corrupted = brief.model_dump()
    corrupted["evidence"][2]["structured_pay_disclosed"] = False
    with pytest.raises(ValidationError, match="pay disclosure count"):
        type(brief).model_validate(corrupted)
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


def _salary(lower: int, upper: int, tier: str = "", currency: str = "USD") -> Salary:
    return Salary(minimum=lower, maximum=upper, currency=currency, period="year", tier=tier)


@pytest.mark.parametrize(
    ("market", "bounds"),
    [
        ("New York City", (275_000, 335_000)),
        ("NYC, USA", (275_000, 335_000)),
        ("San Francisco", (275_000, 335_000)),
        ("Dallas", (245_000, 300_000)),
        ("Denver", (245_000, 300_000)),
        ("Ontario, Canada", None),
        ("United States", None),
        ("Worldwide", None),
    ],
)
def test_pay_uses_requested_geography_across_secondary_addresses(
    market: str, bounds: tuple[int, int] | None
) -> None:
    tier = "USA - California, New York and Washington"
    posting = post(1, _salary(275_000, 335_000, tier), _salary(245_000, 300_000, "USA - All Other States"))
    posting.location = (
        "United States, San Francisco, California; Toronto, Ontario, Canada; New York, United States;"
        "Dallas, TX, US; Denver, CO, US"
    )
    brief = create_brief(HiringRequest(role="Data Engineer", location=market), [posting], [], [], [], [])
    assert brief.metrics.pay_disclosed == 1
    pay = brief.evidence[0].annual_base_pay
    assert ((pay.minimum, pay.maximum) if pay else None) == bounds
    assert brief.metrics.usable_pay == int(bounds is not None)
    if pay is not None:
        assert brief.metrics.pay and brief.metrics.pay.median == (pay.minimum + pay.maximum) / 2
        assert pay.tier in brief_markdown(brief) and pay.tier == (
            tier if bounds == (275_000, 335_000) else "USA - All Other States"
        )
    else:
        assert brief.metrics.pay is None and "annual_base_pay" not in brief.evidence[0].model_dump()


def test_more_specific_metro_overrides_state_or_national_tier() -> None:
    employer_tiers = post(
        1,
        _salary(80, 90, "US base salary"),
        _salary(100, 110, "California"),
        _salary(130, 150, "SF & NYC"),
        _salary(90, 95, "London, UK"),
    )
    employer_tiers.location = "San Francisco, CA, US; Los Angeles, CA, US; New York, NY, USA; London, UK"
    for city, expected in [("San Francisco", 140), ("Los Angeles", 105), ("London, UK", 92.5)]:
        band, _ = pay_statistics([employer_tiers], "USD", city)
        assert band is not None and band.median == expected
    for broad in ("California", "USA", "Worldwide"):
        assert pay_statistics([employer_tiers], "USD", broad) == (None, [])


def test_salary_comparison_uses_the_geography_in_the_executed_query() -> None:
    posting = post(1, _salary(120_000, 150_000, "California"), _salary(90_000, 110_000, "US"))
    posting.location = "Los Angeles, California, United States"
    query = SearchQuery(titles=["Data Engineer"], location="California", days=30, target=12, as_of=TODAY)
    attempt = SearchAttempt(
        attempt=1, matched=1, added=1, source="test", boards=["ramp"], choice="model", query=query
    )
    request = HiringRequest(role="Data Engineer", location="California statewide")
    brief = create_brief(request, [posting], [attempt], [], [], [])
    assert brief.metrics.pay and brief.metrics.pay.median == 135_000
    assert brief.evidence[0].annual_base_pay and brief.evidence[0].annual_base_pay.tier == "California"


def test_ambiguous_unlabelled_tiers_unknown_zones_and_mismatched_currency_are_excluded() -> None:
    legacy = post(1, _salary(60, 100), _salary(100, 140))
    opaque = post(2, _salary(75, 90, "Zone B"), _salary(110, 125, "Zone A"))
    conflicting = post(3, _salary(110, 130, "NYC"), _salary(150, 160, "New York City"))
    same_bounds = post(4, _salary(40, 50, "NYC"), _salary(40, 50, "New York City"))
    foreign = post(5, _salary(10, 12, "Canada", currency="CAD"))
    levels = post(6, _salary(80, 90, "L5: NYC"), _salary(100, 120, "L6: NYC"))
    band, ids = pay_statistics([legacy, opaque, conflicting, same_bounds, foreign, levels], "USD", "NYC")
    assert ids == ["4"] and band is not None and band.median == 45


@pytest.mark.parametrize(
    ("count", "employers", "insufficient"), [(0, 0, True), (9, 3, True), (10, 1, True), (10, 2, False)]
)
def test_outlook_abstains_on_low_evidence_across_json_markdown_and_legacy_reads(
    count: int, employers: int, insufficient: bool
) -> None:
    postings = [
        post(index).model_copy(update={"employer": f"Employer {index % employers}"}) for index in range(count)
    ]
    brief = create_brief(HiringRequest(role="Data Engineer", location="Delhi"), postings, [], [], [], [])
    assert brief.outlook.level == "Competitive"
    assert brief.outlook.evidence_status == ("insufficient_evidence" if insufficient else "supported")
    markdown = brief_markdown(brief)
    assert ("Hiring outlook · Insufficient posting evidence" in markdown) is insufficient
    assert ("Hiring outlook · Competitive" in markdown) is (not insufficient)
    assert ("Insufficient posting evidence" in brief.summary) is insufficient
    old = brief.model_dump()
    del old["outlook"]["evidence_status"]
    reread = type(brief).model_validate(old)
    assert reread.outlook.display_label == brief.outlook.display_label
    if insufficient:
        assert f"{count} matching posting" in reread.outlook.reason
        assert "at least 10 postings from two employers" in reread.outlook.reason
        old["outlook"]["evidence_status"] = "supported"
        with pytest.raises(ValidationError, match="supported outlook"):
            type(brief).model_validate(old)


def test_geographic_qualifiers_other_states_and_foreign_currency_do_not_leak() -> None:
    mixed = post(
        1,
        _salary(80, 90),
        _salary(100, 120, "Toronto, Canada", currency="CAD"),
        _salary(130, 150, "Portland, OR"),
        _salary(170, 200, "Oregon"),
    )
    mixed.location = "Toronto, Canada; Portland, OR, US; Eugene, OR, US"
    assert pay_statistics([mixed], "USD", "Toronto") == (None, [])
    for market, expected in [("Toronto", 110), ("Eugene, OR", 185), ("Portland, OR", 140)]:
        band, _ = pay_statistics([mixed], "CAD" if market == "Toronto" else "USD", market)
        assert band is not None and band.median == expected
    ambiguous_name = mixed.model_copy(update={"location": "Portland, OR, US; Portland, ME, US"})
    assert pay_statistics([ambiguous_name], "USD", "Portland") == (None, [])
    only_other = post(2, _salary(150, 190, "USA - All Other States"))
    assert pay_statistics([only_other], "USD", "Seattle") == (None, [])
    undecodable = post(3, _salary(100, 110, "Nationwide"), _salary(130, 150, "US Tier 2"))
    undecodable.location = "Dallas, TX, US"
    assert pay_statistics([undecodable], "USD", "Dallas") == (None, [])


def test_ordered_but_incorrect_percentile_is_rejected_against_posting_sources() -> None:
    postings = [post(1, _salary(90, 110)), post(2, _salary(100, 140)), post(3, _salary(130, 150))]
    brief = create_brief(HiringRequest(role="Data Engineer", location="Delhi"), postings, [], [], [], [])
    for skill_detail in (True, False):
        wrong = brief.model_dump()
        if not skill_detail:
            for row in wrong["evidence"]:
                row.pop("skill_evidence", None)
        band = wrong["metrics"]["pay"]
        assert band["p25"] == 110 and band["median"] == 120 and band["p75"] == 130
        band["median"] = 125
        with pytest.raises(ValidationError, match="annual base-pay ranges"):
            type(brief).model_validate(wrong)
