"""Reconcile the published sample runs using only the files distributed in a clone."""

import csv
import re
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import quantiles

import pytest

from talent_scout.render import brief_markdown
from talent_scout.schemas import CountedName, MarketBrief

_SAMPLES = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture(params=["clear", "clarified"])
def sample(request: pytest.FixtureRequest) -> tuple[Path, MarketBrief]:
    folder = _SAMPLES / request.param
    return folder, MarketBrief.model_validate_json((folder / "brief.json").read_bytes())


def test_brief_and_review_history(sample: tuple[Path, MarketBrief]) -> None:
    folder, brief = sample
    assert (folder / "brief.md").read_text() == brief_markdown(brief)
    history = (folder / "questions.md").read_text()
    assert f"| Final | {brief.request.role} | {brief.request.location} |" in history
    questions, review = history.split("## Search plan review")
    exchanges = re.findall(r"^\d+\. \*\*(.+)\*\*\n\n   \*\*Answer\*\* · (.+)$", questions, re.MULTILINE)
    assert exchanges == [(entry.question.prompt, entry.answer) for entry in brief.run_notes.clarifications]
    approval = brief.run_notes.approval
    assert approval is not None
    if folder.name == "clear":
        assert "| Submitted | Software Engineer | San Francisco |" in questions
        assert (brief.request.role, brief.request.location) == ("Software Engineer", "San Francisco")
        assert not exchanges and "no clarifying questions" in questions
        assert approval.action == "approve" and approval.proposed == approval.approved
        assert "approved the proposed plan before fetching" in review
    else:
        assert "| Submitted | Engineer | New York |" in questions
        assert (brief.request.role, brief.request.location) == ("Software Engineer", "New York City")
        assert [answer for _, answer in exchanges] == ["Software Engineer", "New York City"]
        assert approval.action == "edit" and (approval.proposed.days, approval.approved.days) == (30, 28)
        assert "| Initial lookback | 30 days | 28 days |" in review


def _rank(counts: Counter[str], limit: int) -> list[CountedName]:
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))
    return [CountedName(name=name, count=count) for name, count in ordered[:limit]]


def test_posting_evidence_and_metrics(sample: tuple[Path, MarketBrief]) -> None:
    folder, brief = sample
    with (folder / "evidence.csv").open(newline="") as evidence:
        rows = list(csv.DictReader(evidence))
    assert len({row["posting_id"] for row in rows}) == len(rows)
    for row in rows:
        source, board, job = row["posting_id"].split(":")
        assert source == "ashby" and row["source_url"] == f"https://jobs.ashbyhq.com/{board}/{job}"
        assert row["structured_pay_disclosed"] in {"true", "false"}
        assert bool(row["annual_usd_low"]) == bool(row["annual_usd_high"])

    seen: set[str] = set()
    selected: list[str] = []
    attempts = brief.run_notes.attempts
    for attempt in attempts:
        column = f"attempt_{attempt.attempt}_{attempt.query.days}d_match_rank"
        ranked = sorted((int(row[column]), row["posting_id"]) for row in rows if row[column])
        assert [rank for rank, _ in ranked] == list(range(1, attempt.matched + 1))
        seen.update(posting for _, posting in ranked)
        combined = dict.fromkeys([*selected, *(posting for _, posting in ranked[: attempt.query.target])])
        previous = len(selected)
        selected = list(combined)[: attempt.query.target]
        assert len(selected) - previous == attempt.added
    assert seen == {row["posting_id"] for row in rows}
    assert brief.metrics.matching_postings == max(attempt.matched for attempt in attempts)
    retained = sorted(
        (row for row in rows if row["retained_order"]), key=lambda row: int(row["retained_order"])
    )
    for number, (row, posting) in enumerate(zip(retained, brief.evidence, strict=True), 1):
        assert row["retained_order"] == str(number)
        assert posting.published_at is not None
        assert (
            row["posting_id"],
            row["source_url"],
            row["title"],
            row["employer"],
            row["location"],
            row["published_at"],
        ) == (
            posting.id,
            posting.url,
            posting.title,
            posting.employer,
            posting.location,
            posting.published_at.isoformat(),
        )
        # Current briefs carry the per-post details alongside each independently exported CSV row.
        if posting.skill_evidence is not None:
            assert row["skills_counted"] == " | ".join(item.skill for item in posting.skill_evidence)
            pay_source = posting.annual_base_pay
            assert row["annual_usd_low"] == (f"{pay_source.minimum:.2f}" if pay_source else "")
            assert row["annual_usd_high"] == (f"{pay_source.maximum:.2f}" if pay_source else "")
            assert row["pay_tier"] == (pay_source.tier if pay_source else "")
        if posting.structured_pay_disclosed is not None:
            assert posting.structured_pay_disclosed == (row["structured_pay_disclosed"] == "true")
    assert selected == [row["posting_id"] for row in retained]
    metrics = brief.metrics
    assert len(retained) == metrics.postings == brief.run_notes.postings_analyzed
    as_of = brief.run_notes.as_of
    assert metrics.posted_last_30 == sum(
        0 <= (as_of - date.fromisoformat(row["published_at"])).days < 30 for row in retained
    )
    assert metrics.employers == _rank(Counter(row["employer"] for row in retained), 6)
    skilled = [row for row in retained if row["skills_counted"]]
    assert metrics.skills == _rank(
        Counter(skill for row in skilled for skill in set(row["skills_counted"].split(" | "))), 10
    )
    assert metrics.pay_disclosed == sum(row["structured_pay_disclosed"] == "true" for row in retained)
    comparable = [row for row in retained if row["annual_usd_low"]]
    assert all(row["structured_pay_disclosed"] == "true" for row in comparable)
    ranges = [(float(row["annual_usd_low"]), float(row["annual_usd_high"])) for row in comparable]
    assert all(0 < low <= high for low, high in ranges)
    pay = metrics.pay
    assert pay is not None and pay.currency == brief.request.currency == "USD"
    assert pay.observations == metrics.usable_pay == len(ranges)
    assert (pay.min, pay.max) == (min(low for low, _ in ranges), max(high for _, high in ranges))
    quartiles = quantiles([(low + high) / 2 for low, high in ranges], method="inclusive")
    assert [pay.p25, pay.median, pay.p75] == [round(value, 2) for value in quartiles]
    assert brief.recommendations.salary_band == pay
    assert brief.recommendations.lead_skills == [item.name for item in metrics.skills[:4] if item.count >= 2]
    skill_support = skilled
    if all(posting.skill_evidence is not None for posting in brief.evidence):
        skill_support = [
            row for row in skilled if metrics.skills[0].name in row["skills_counted"].split(" | ")
        ]
    citations = {item.key: item.posting_ids for item in brief.insights}
    assert citations == {
        "demand": selected,
        "compensation": [row["posting_id"] for row in comparable],
        "skills": [row["posting_id"] for row in skill_support],
    }
    assert all(item.evidence_count == len(item.posting_ids) for item in brief.insights)
