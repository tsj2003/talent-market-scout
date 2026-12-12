"""Render the validated brief for human review and audit."""

import re

from .schemas import MarketBrief, PayBand


def _text(value: str) -> str:
    return re.sub(r"([\\`*_[\]<>|#])", r"\\\1", " ".join(value.split()))


def _band(pay: PayBand) -> str:
    return f"{pay.currency} {pay.p25:,.0f}–{pay.p75:,.0f} / year"


def brief_markdown(brief: MarketBrief) -> str:
    report = [
        f"# {_text(brief.request.role)} · {_text(brief.request.location)}",
        "",
        _text(brief.summary),
        "",
        f"**Hiring outlook · {brief.outlook.display_label}**",
        "",
        _text(brief.outlook.reason),
        "",
        "## Insights",
        "",
    ]
    evidence_number = {posting.id: index for index, posting in enumerate(brief.evidence, 1)}
    for insight in brief.insights:
        citations = ", ".join(str(evidence_number[posting_id]) for posting_id in insight.posting_ids)
        report += [
            f"### {insight.title}",
            "",
            f"**{insight.confidence} confidence · {insight.evidence_count} postings**",
            "",
            _text(insight.finding),
            "",
        ]
        if citations:
            report += [f"Evidence IDs · {citations}", ""]
    if pay := brief.metrics.pay:
        report += [
            f"Observed range · {pay.currency} {pay.min:,.0f}–{pay.max:,.0f} / year",
            f"Middle 50% of posting midpoints · {_band(pay)}",
            "",
        ]
    if brief.metrics.employers:
        report += ["### Top employers", ""]
        report += [f"- {_text(item.name)} · {item.count}" for item in brief.metrics.employers]
        report += [""]
    if brief.metrics.skills:
        report += ["### Skill frequencies", ""]
        report += [f"- {_text(item.name)} · {item.count}" for item in brief.metrics.skills]
        report += [""]
    band = brief.recommendations.salary_band
    skills = ", ".join(_text(skill) for skill in brief.recommendations.lead_skills)
    report += [
        "## Recommendations",
        "",
        f"- Job title · {_text(brief.recommendations.job_title)}",
        f"- Advertised base pay · {_band(band) if band else 'Insufficient comparable evidence for a pay recommendation'}",
        f"- Skills to lead with · {skills or 'Insufficient repeated skill evidence'}",
        "",
        "## Run notes",
        "",
        f"- Date · {brief.run_notes.as_of.isoformat()}",
        f"- Postings analyzed · {brief.run_notes.postings_analyzed}",
    ]
    for item in brief.run_notes.clarifications:
        report += [f"- {_text(item.question.prompt)} → {_text(item.answer) or '(blank answer)'}"]
    if approval := brief.run_notes.approval:
        report += [f"- Search plan decision · {approval.action}"]
        for label, reviewed in (("Proposed", approval.proposed), ("Approved", approval.approved)):
            titles = ", ".join(_text(title) for title in reviewed.titles)
            report += [
                f"  - {label} · {titles} · {_text(reviewed.location)} · {reviewed.work_mode} · "
                f"seniority {_text(reviewed.seniority) or 'any'} · up to {reviewed.days} days initially · "
                f"target {reviewed.target} · as of {reviewed.as_of.isoformat()}"
            ]
    for attempt in brief.run_notes.attempts:
        query = attempt.query
        report += [
            f"- Attempt {attempt.attempt} · {query.days} days · {_text(attempt.source)} · "
            f"{attempt.choice} choice · {attempt.matched} matched · {attempt.added} added",
            f"  - Titles · {', '.join(_text(title) for title in query.titles)}",
            f"  - Boards · {', '.join(_text(board) for board in attempt.boards) or 'None available'}",
        ]
        report += [f"  - {_text(issue.board)} · {_text(issue.code)}" for issue in attempt.issues]
    report += [f"- {_text(note)}" for note in brief.run_notes.assumptions]
    report += ["", "## Sources", ""]
    for posting in brief.evidence:
        label = f"{_text(posting.title)} · {_text(posting.employer)}"
        reported = posting.published_at.isoformat() if posting.published_at else "date unavailable"
        url = posting.url.replace("(", "%28").replace(")", "%29").replace("<", "%3C").replace(">", "%3E")
        report += [
            f"{evidence_number[posting.id]}. [{label}]({url}) · {_text(posting.location)} · {reported}"
        ]
        if pay_source := posting.annual_base_pay:
            tier = f" · {_text(pay_source.tier)}" if pay_source.tier else ""
            report.append(
                f"   - Annual base pay · {pay_source.currency} {pay_source.minimum:,.2f}–"
                f"{pay_source.maximum:,.2f}{tier}"
            )
        elif posting.structured_pay_disclosed:
            report.append(
                "   - Structured base pay disclosed. No comparable range for this market and currency."
            )
    if not brief.evidence:
        report += ["The search returned zero matching postings."]
    if any(item.skill_evidence for item in brief.evidence):
        report += ["", "## Skill evidence", ""]
        for posting in brief.evidence:
            for mention in posting.skill_evidence or []:
                report.append(
                    f"- [{evidence_number[posting.id]}] {_text(mention.skill)} · “{_text(mention.quote)}”"
                )
    return "\n".join(report) + "\n"
