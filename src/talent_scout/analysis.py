"""Compute auditable market metrics from normalized job postings."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from math import floor

from .schemas import (
    Clarification,
    CountedName,
    Evidence,
    HiringRequest,
    Insight,
    MarketBrief,
    MarketMetrics,
    Outlook,
    PayBand,
    Period,
    PlanApproval,
    Posting,
    Recommendations,
    RunNotes,
    SearchAttempt,
    SkillObservation,
)

_ALIAS_GROUPS = {
    "PostgreSQL": ("PostgreSQL", "Postgres"),
    "JavaScript": ("JavaScript", "JS", "ECMAScript"),
    "TypeScript": ("TypeScript",),
    "Node.js": ("Node.js", "NodeJS"),
    "React": ("React", "React.js", "ReactJS"),
    "Python": ("Python",),
    "Go": ("Golang", "Go language"),
    "Rust": ("Rust",),
    "Java": ("Java",),
    "C++": ("C++",),
    "C#": ("C#",),
    "SQL": ("SQL",),
    "MySQL": ("MySQL",),
    "Redis": ("Redis",),
    "Kubernetes": ("Kubernetes", "K8s"),
    "Docker": ("Docker",),
    "AWS": ("AWS", "Amazon Web Services"),
    "Azure": ("Azure", "Microsoft Azure"),
    "Google Cloud": ("Google Cloud", "GCP"),
    "Terraform": ("Terraform",),
    "CI/CD": ("CI/CD", "continuous integration", "continuous delivery"),
    "REST APIs": ("REST API", "REST APIs", "RESTful APIs"),
    "GraphQL": ("GraphQL",),
    "Distributed systems": ("distributed systems",),
    "System design": ("system design",),
    "Data modeling": ("data modeling", "data modelling"),
    "Machine learning": ("machine learning",),
    "PyTorch": ("PyTorch",),
    "LLMs": ("LLMs", "large language models"),
    "Snowflake": ("Snowflake",),
    "BigQuery": ("BigQuery",),
    "dbt": ("dbt",),
    "Tableau": ("Tableau",),
    "Power BI": ("Power BI",),
    "Excel": ("Microsoft Excel",),
    "Apache Spark": ("Apache Spark", "PySpark"),
    "ETL": ("ETL", "ELT"),
    "Airflow": ("Airflow",),
    "Figma": ("Figma",),
    "Accessibility": ("accessibility", "WCAG"),
    "A/B testing": ("A/B testing",),
    "Data analysis": ("data analysis", "data analytics"),
}
_BY_ALIAS = {alias.casefold(): name for name, aliases in _ALIAS_GROUPS.items() for alias in aliases}
_ANNUAL: dict[Period, int] = {"hour": 2080, "day": 260, "week": 52, "month": 12, "year": 1}


def _tidy(value: str) -> str:
    return " ".join(value.split()).casefold()


@lru_cache(maxsize=1024)
def _word(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w]){re.escape(term.casefold())}(?![\w])")


_NEGATED_PREFIX = re.compile(r"(?:no|without)(?:\s+(?:prior|experience|knowledge|with|of|in)){0,4}\s+$")
_NEGATED_SUFFIX = re.compile(
    r"^\s+(?:(?:experience|knowledge)\s+)?(?:(?:is|are)\s+)?not\s+(?:required|necessary|needed|mandatory)"
)


def _skill_present(text: str, term: str) -> bool:
    return any(
        not _NEGATED_PREFIX.search(text[max(0, match.start() - 45) : match.start()])
        and not _NEGATED_SUFFIX.search(text[match.end() : match.end() + 45])
        for match in _word(term).finditer(text)
    )


def skills_by_post(
    postings: Iterable[Posting], observations: Iterable[SkillObservation]
) -> dict[str, set[str]]:
    source_text = {posting.id: _tidy(posting.description) for posting in postings}
    skills: dict[str, set[str]] = {posting_id: set() for posting_id in source_text}

    additional: dict[str, dict[str, str]] = defaultdict(dict)
    for observation in observations:
        description = source_text.get(observation.posting_id, "")
        for mention in observation.skills:
            quote = _tidy(mention.quote)
            name = " ".join(mention.skill.split()).strip(".,:;")
            normalized = _tidy(name)
            aliases = _ALIAS_GROUPS.get(_BY_ALIAS.get(normalized, ""), (normalized,))
            if (
                len(quote) < 5
                or quote not in description
                or len(normalized) < 2
                or not any(letter.isalpha() for letter in normalized)
                or not any(_skill_present(quote, alias) for alias in aliases)
            ):
                continue
            canonical = _BY_ALIAS.get(normalized, name)
            additional[canonical.casefold()][observation.posting_id] = canonical
    for variants in additional.values():
        canonical = min(variants.values(), key=lambda item: (item.casefold(), item))
        for posting_id in variants:
            skills[posting_id].add(canonical)
    for posting_id, terms in skills.items():
        if not terms:
            terms.update(
                name
                for name, aliases in _ALIAS_GROUPS.items()
                if any(_skill_present(source_text[posting_id], alias) for alias in aliases)
            )
    return skills


def _percentile(values: list[float], quantile: float) -> float:
    index = (len(values) - 1) * quantile
    lower = floor(index)
    upper = min(lower + 1, len(values) - 1)
    return round(values[lower] + (values[upper] - values[lower]) * (index - lower), 2)


def pay_statistics(postings: list[Posting], currency: str) -> tuple[PayBand | None, list[str]]:
    ranges: dict[str, tuple[float, float]] = {}
    for posting in postings:
        bands = [salary for salary in posting.salaries if salary.currency == currency]
        if bands:
            ranges[posting.id] = (
                min(band.minimum * _ANNUAL[band.period] for band in bands),
                max(band.maximum * _ANNUAL[band.period] for band in bands),
            )
    if not ranges:
        return None, []
    values = sorted((lower + upper) / 2 for lower, upper in ranges.values())
    return (
        PayBand(
            currency=currency,
            min=min(lower for lower, _ in ranges.values()),
            p25=max(0.01, _percentile(values, 0.25)),
            median=max(0.01, _percentile(values, 0.50)),
            p75=max(0.01, _percentile(values, 0.75)),
            max=max(upper for _, upper in ranges.values()),
            observations=len(values),
        ),
        list(ranges),
    )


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
    pay, pay_ids = pay_statistics(postings, request.currency)
    extracted = skills_by_post(postings, observations)
    skills = _rank(Counter(skill for found in extracted.values() for skill in found), 10)
    skill_ids = [posting_id for posting_id, found in extracted.items() if found]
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
    if strong_scope and recent >= 45 and len(employers) >= 6:
        outlook = Outlook(
            level="Hard to fill",
            reason=f"{recent} recent openings across a broad employer sample indicate strong demand.",
        )
    elif count >= 15 and recent <= 5 and board_count >= 4 and source_issues == 0:
        outlook = Outlook(
            level="Favourable",
            reason=f"Only {recent} openings were recent across the boards checked, suggesting less immediate competition.",
        )
    else:
        reason = f"{recent} recent postings indicate ongoing demand in the boards checked."
        if count < target or source_issues:
            reason = f"The {count}-posting sample supports a cautious baseline until local supply and broader demand are known."
        outlook = Outlook(level="Competitive", reason=reason)
    notes = [
        *assumptions,
        "Volume covers the configured public job boards and search window.",
        "Publication dates reflect the source's latest publication and can include reposts.",
        "Annualization uses 2,080 hours, 260 work days, 52 weeks, and 12 months. Percentiles use one range midpoint per posting.",
        "Pay disclosure counts parseable structured base pay in any currency. Comparable figures use the requested currency. Currency conversion is excluded. Multiple bands in the same currency are combined across published tiers.",
        "Skill counts prefer source-grounded model extraction. Postings without usable model evidence use a limited dictionary of visible skill mentions.",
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
                published_at=post.published_at,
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
