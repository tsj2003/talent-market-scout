"""Compute auditable market metrics from normalized job postings."""

from collections import Counter
from datetime import UTC, datetime, timedelta

from .compensation import comparable_base_pay
from .intake import geography
from .schemas import (
    AnnualBasePay,
    Clarification,
    CountedName,
    Evidence,
    HiringRequest,
    Insight,
    MarketBrief,
    MarketMetrics,
    Outlook,
    PayBand,
    PlanApproval,
    Posting,
    Recommendations,
    RunNotes,
    SearchAttempt,
    SkillObservation,
)
from .skills import evidence_by_post
from .skills import skills_by_post as skills_by_post


def _tidy(value: str) -> str:
    return " ".join(value.split()).casefold()


def _pay_by_post(postings: list[Posting], currency: str, location: str) -> dict[str, AnnualBasePay]:
    return {
        posting.id: pay
        for posting in postings
        if (pay := comparable_base_pay(posting, currency, location)) is not None
    }


def pay_statistics(
    postings: list[Posting], currency: str, location: str = ""
) -> tuple[PayBand | None, list[str]]:
    ranges = _pay_by_post(postings, currency, location)
    return PayBand.from_sources(currency, ranges.values()), list(ranges)


def _rank(counts: Counter[str], limit: int) -> list[CountedName]:
    return [
        CountedName(name=name, count=count)
        for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[
            :limit
        ]
    ]


def _insight(
    key: str,
    title: str,
    finding: str,
    posting_ids: list[str],
    total: int,
    strong_scope: bool,
) -> Insight:
    count = len(posting_ids)
    coverage = count / max(total, 1)
    confidence = (
        "High" if strong_scope and count >= 30 and coverage >= 0.6 else "Medium" if count >= 10 else "Low"
    )
    return Insight.model_validate(
        {
            "key": key,
            "title": title,
            "finding": finding,
            "confidence": confidence,
            "evidence_count": count,
            "posting_ids": posting_ids,
        }
    )


def create_brief(
    request: HiringRequest,
    postings: list[Posting],
    attempts: list[SearchAttempt],
    clarifications: list[Clarification],
    observations: list[SkillObservation],
    assumptions: list[str],
    approval: PlanApproval | None = None,
) -> MarketBrief:
    as_of = attempts[0].query.as_of if attempts else datetime.now(UTC).date()
    count = len(postings)
    matched = max(count, max((attempt.matched for attempt in attempts), default=0))
    ids = [posting.id for posting in postings]
    employers: Counter[str] = Counter()
    employer_labels: dict[str, str] = {}
    for posting in postings:
        label = employer_labels.setdefault(_tidy(posting.employer), posting.employer)
        employers[label] += 1
    window_start = as_of - timedelta(days=min(29, as_of.toordinal() - 1))
    recent = sum(
        posting.published_at is not None and window_start <= posting.published_at <= as_of
        for posting in postings
    )
    disclosed = sum(bool(posting.salaries) for posting in postings)
    pay_location = attempts[0].query.location if attempts else geography(request.location)
    pay_ranges = _pay_by_post(postings, request.currency, pay_location)
    pay = PayBand.from_sources(request.currency, pay_ranges.values())
    pay_ids = list(pay_ranges)
    evidence = evidence_by_post(postings, observations)
    extracted = {key: {mention.skill for mention in mentions} for key, mentions in evidence.items()}
    skills = _rank(Counter(skill for found in extracted.values() for skill in found), 10)
    skill_ids = [posting_id for posting_id, found in extracted.items() if skills and skills[0].name in found]
    employer_ranks = _rank(employers, 6)
    source_issues = sum(len(attempt.issues) for attempt in attempts)
    target = attempts[0].query.target if attempts else 30
    board_count = len({board for attempt in attempts for board in attempt.boards})
    strong_scope = count >= target and board_count >= 4 and len(employers) >= 3 and source_issues == 0
    title = request.role
    location = request.location
    employer_hint = (
        f" {employer_ranks[0].name} leads this sample with {employer_ranks[0].count}." if employers else ""
    )
    demand = f"{count} analyzed postings across {len(employers)} employers include {recent} published in the last 30 days."
    if matched > count:
        demand = f"The widest matching query returned {matched} relevant postings. {demand}"
    share = f"{disclosed / count:.0%}" if count else "0%"
    pay_summary = (
        f"{disclosed} of {count} postings ({share}) disclosed structured base pay. "
        f"{len(pay_ids)} were comparable in {request.currency}, with an annual median of {pay.median:,.0f}."
        if pay
        else f"{disclosed} of {count} postings ({share}) disclosed structured base pay. "
        f"No comparable annual figures were available in {request.currency}."
    )
    skill_summary = (
        f"{skills[0].name} appeared in {skills[0].count} unique postings, the most frequent verifiable skill."
        if skills
        else "The retrieved descriptions contain too little verifiable skill evidence to rank requirements."
    )
    abstention = Outlook.insufficient(count, len(employers))
    if abstention is not None:
        outlook = abstention
    elif strong_scope and recent >= 45 and len(employers) >= 6:
        outlook = Outlook(
            level="Hard to fill",
            evidence_status="supported",
            reason=f"{recent} recent openings across a broad employer sample indicate strong demand.",
        )
    elif count >= 15 and recent <= 5 and board_count >= 4 and source_issues == 0:
        outlook = Outlook(
            level="Favourable",
            evidence_status="supported",
            reason=f"Only {recent} openings were recent across the boards checked, suggesting less immediate competition.",
        )
    else:
        reason = f"{recent} recent postings indicate ongoing demand in the boards checked."
        if count < target or source_issues:
            reason = f"The {count}-posting sample supports a cautious baseline until local supply and broader demand are known."
        outlook = Outlook(level="Competitive", reason=reason, evidence_status="supported")
    notes = [
        *assumptions,
        "Volume covers the configured public job boards and search window.",
        "Publication dates reflect the source's latest publication and can include reposts.",
        "Annualization uses 2,080 hours, 260 work days, 52 weeks, and 12 months. Percentiles use one range midpoint per posting.",
        "Pay disclosure counts structured base pay in any currency. Comparisons use the most specific applicable range in the requested currency. Ambiguous tiers, other markets and other currencies are excluded.",
        "Skill counts combine verified model proposals with a curated vocabulary. Each counted skill links to a qualification or duty excerpt and counts once per posting.",
        "Hiring outlook uses observed job demand as a proxy. Candidate supply, applicants, and time-to-hire are unavailable.",
    ]
    if count < target:
        notes.append(f"Search finished with {count} of the {target} desired matching postings.")
    if matched > count:
        notes.append(
            f"The analysis cap retained {count} of up to {matched} relevant postings returned by an individual query."
        )
    if source_issues:
        notes.append("Some boards returned a warning or error. See the individual search attempts.")
    if pay and len(pay_ids) < 5:
        notes.append("A recommendation requires at least five comparable salary postings.")
    return MarketBrief(
        request=request,
        summary=(
            f"The search found {matched} matching openings for {title} in {location} across the boards checked. "
            f"Of {count} analyzed postings, {recent} were published in the last 30 days."
            + (" Insufficient posting evidence to grade hiring conditions." if abstention else "")
        ),
        insights=[
            _insight("demand", "Demand and volume", demand + employer_hint, ids, count, strong_scope),
            _insight("compensation", "Compensation", pay_summary, pay_ids, count, strong_scope),
            _insight("skills", "Requested skills", skill_summary, skill_ids, count, strong_scope),
        ],
        recommendations=Recommendations(
            job_title=title,
            salary_band=pay if len(pay_ids) >= 5 else None,
            lead_skills=[item.name for item in skills[:4] if item.count >= 2],
        ),
        outlook=outlook,
        metrics=MarketMetrics(
            postings=count,
            matching_postings=matched,
            posted_last_30=recent,
            pay_disclosed=disclosed,
            usable_pay=len(pay_ids),
            pay=pay,
            employers=employer_ranks,
            skills=skills,
        ),
        evidence=[
            Evidence(
                id=post.id,
                title=post.title,
                employer=post.employer,
                url=post.url,
                location=post.location,
                skill_evidence=evidence[post.id],
                published_at=post.published_at,
                annual_base_pay=pay_ranges.get(post.id),
                structured_pay_disclosed=bool(post.salaries),
            )
            for post in postings
        ],
        run_notes=RunNotes(
            clarifications=clarifications,
            approval=approval,
            postings_analyzed=count,
            assumptions=list(dict.fromkeys(notes)),
            attempts=attempts,
            as_of=as_of,
        ),
    )
