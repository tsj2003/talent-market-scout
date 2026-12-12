import pytest
from pydantic import ValidationError

from talent_scout.analysis import create_brief, pay_statistics
from talent_scout.render import brief_markdown
from talent_scout.schemas import (
    HiringRequest,
    MarketBrief,
    Posting,
    Salary,
    SkillEvidence,
    SkillMention,
    SkillObservation,
)
from talent_scout.skills import evidence_by_post, ground_proposals, qualification_excerpt


def posting(description: str) -> Posting:
    return Posting(
        id="listing-1",
        title="Materials Scientist",
        employer="Example Lab",
        location="Seattle",
        url="https://example.test/role",
        board="example",
        description=description,
    )


def test_qualified_technology_mentions_count_once_per_source() -> None:
    row = posting("Required skills:\nPython proficiency is required. Fluency in French is essential.")
    observed = SkillObservation(
        posting_id=row.id,
        skills=[
            SkillMention(skill="Python proficiency", quote="Python proficiency is required."),
            SkillMention(skill="French fluency", quote="Fluency in French is essential."),
        ],
    )
    skills = evidence_by_post([row], [observed])[row.id]
    assert {item.skill for item in skills} == {"Python", "French fluency"}
    assert all(item.quote in row.description for item in skills)


def test_late_section_grounding_includes_open_vocabulary_and_honors_boundaries() -> None:
    source = (
        "About us\n"
        + "Our customers build Python and PostgreSQL workflows. " * 32
        + "\nRequired skills:\nExperience with ellipsometry, Raman spectroscopy, and XRD.\n"
        "No experience with Rust, SQL or Swift is needed.\n"
        "Develop optical systems using Python and phase unwrapping.\n"
        "What we offer\nOur optional club teaches JavaScript and Figma."
    )
    record = posting(source)
    proposals = [
        SkillMention(skill="phase unwrapping", quote="using Python and phase unwrapping."),
        SkillMention(skill="Figma", quote="club teaches JavaScript and Figma."),
        SkillMention(skill="Rust", quote="experience with Rust, SQL"),
        SkillMention(skill="PostgreSQL", quote="build Python and PostgreSQL workflows."),
    ]
    evidence = evidence_by_post([record], [SkillObservation(posting_id=record.id, skills=proposals)])[
        record.id
    ]
    assert {m.skill for m in evidence} == {
        "Ellipsometry",
        "Raman spectroscopy",
        "XRD",
        "Python",
        "phase unwrapping",
    }
    assert all(item.quote in source and 3 <= len(item.quote.split()) <= 8 for item in evidence)
    excerpt = qualification_excerpt(source)
    assert "phase unwrapping" in excerpt and len(excerpt.encode()) <= 1000
    assert all(line in source for line in excerpt.splitlines())
    assert "Experience with ellipsometry, Raman spectroscopy, and XRD." in excerpt


def test_company_audience_and_quote_with_changed_case_are_rejected() -> None:
    source = (
        "We build the platform finance teams use to design forecasts. "
        "Design workshops for finance teams and conduct service blueprinting."
    )
    row = posting(source)
    proposals = [
        SkillMention(skill="finance teams", quote="platform finance teams use to design forecasts."),
        SkillMention(skill="finance teams", quote="Design workshops for finance teams"),
        SkillMention(skill="service blueprinting", quote="conduct Service Blueprinting."),
        SkillMention(skill="service blueprinting", quote="and conduct service blueprinting."),
    ]
    assert [(m.skill, m.quote) for m in ground_proposals(row.description, proposals)] == [
        ("service blueprinting", "and conduct service blueprinting.")
    ]


def test_source_details_round_trip_and_validate_rank_citations_and_counts() -> None:
    row = posting("Develop climate models using Python.").model_copy(
        update={"salaries": [Salary(minimum=110, maximum=125, currency="USD", period="hour")]}
    )
    brief = create_brief(HiringRequest(role=row.title, location=row.location), [row], [], [], [], [])
    assert brief.evidence[0].skill_evidence == [SkillEvidence(skill="Python", quote=row.description)]
    markdown = brief_markdown(brief)
    assert "## Skill evidence" in markdown and f"“{row.description}”" in markdown
    assert MarketBrief.model_validate_json(brief.model_dump_json()) == brief

    bad_id = brief.model_dump(mode="json")
    bad_id["insights"][2]["posting_ids"] = ["unknown-id"]
    bad_count = brief.model_dump(mode="json")
    bad_count["insights"][0]["evidence_count"] += 1
    bad_reference = brief.model_dump(mode="json")
    bad_reference["insights"][0]["posting_ids"] *= 2
    bad_reference["insights"][0]["evidence_count"] = 2
    bad_pay = brief.model_dump(mode="json")
    bad_pay["metrics"]["pay"]["p25"] = bad_pay["metrics"]["pay"]["max"]
    bad_rank = brief.model_dump(mode="json")
    bad_rank["metrics"]["skills"][0]["name"] = "Unobserved"
    bad_quote = brief.model_dump(mode="json")
    bad_quote["evidence"][0]["skill_evidence"][0]["quote"] = "Python."
    bad_link = brief.model_dump(mode="json")
    bad_link["evidence"][0]["url"] = "javascript:alert(1)"
    for invalid in [bad_id, bad_count, bad_reference, bad_pay, bad_rank, bad_quote, bad_link]:
        with pytest.raises(ValidationError):
            MarketBrief.model_validate(invalid)


def test_fractional_constant_pay_remains_within_observed_range() -> None:
    row = posting("Develop optical models using Python.").model_copy(
        update={"salaries": [Salary(minimum=12.345, maximum=12.345, currency="USD", period="year")]}
    )
    pay, _ = pay_statistics([row], "USD")
    assert pay and pay.min == pay.p25 == pay.median == pay.p75 == pay.max == 12.345


def test_legacy_report_without_source_details_retains_its_original_citation_scope() -> None:
    rows = [
        posting("Develop climate models using Python.").model_copy(update={"id": str(i)}) for i in range(6)
    ]
    rows += [
        posting("Develop production services using Rust.").model_copy(update={"id": str(i)})
        for i in range(6, 11)
    ]
    brief = create_brief(HiringRequest(role="Developer", location="Seattle"), rows, [], [], [], [])
    skill_insight = next(insight for insight in brief.insights if insight.key == "skills")
    assert skill_insight.evidence_count == 6 and skill_insight.confidence == "Low"
    assert skill_insight.posting_ids == [str(i) for i in range(6)]
    original = brief.model_dump(mode="json")
    for evidence in original["evidence"]:
        del evidence["skill_evidence"]
    older_skills = original["insights"][2]
    older_skills.update(evidence_count=11, posting_ids=[str(i) for i in range(11)], confidence="Medium")
    archived = MarketBrief.model_validate(original)
    assert archived.model_dump(mode="json") == original
    assert "## Skill evidence" not in brief_markdown(archived)

    contradictory = brief.model_dump(mode="json")
    contradictory["insights"][2] = older_skills
    with pytest.raises(ValidationError):
        MarketBrief.model_validate(contradictory)


def test_bounded_capture_does_not_promote_partial_words_or_generic_list_labels() -> None:
    tail = "\nQualifications:\nExperience with ellipsometry, frameworks, XRD, distributed storage syst"
    post = posting(" " * (2200 - len(tail)) + tail)
    # The source adapter trims incoming whitespace, so place filler in a background section.
    post.description = ("About us " + "z" * (2200 - len(tail) - 9)) + tail
    assert len(post.description) == 2200
    proposals = [SkillMention(skill="distributed storage syst", quote="XRD, distributed storage syst")]
    evidence = evidence_by_post([post], [SkillObservation(posting_id=post.id, skills=proposals)])
    assert {item.skill for item in evidence[post.id]} == {"Ellipsometry", "XRD"}


def test_named_tools_do_not_promote_purpose_clauses_or_office_locations() -> None:
    post = posting(
        "Responsibilities:\nOwn the workplace experience in New York City, ensuring the office is welcoming.\n"
        "Use tools like Vesper to clarify intent, draft short reports, and surface risks.\n"
        "Qualifications:\nExperience with ellipsometry, Raman spectroscopy, and XRD."
    )
    terms = {item.skill for item in evidence_by_post([post], [])[post.id]}
    assert terms == {"Ellipsometry", "Raman spectroscopy", "XRD"}


def test_two_word_model_quote_requires_overlapping_skill_and_original_positive_words() -> None:
    source = (
        "Qualifications:\nDemonstrate fluency in Portuguese when interpreting court proceedings.\n"
        "No proficiency in Catalan is required.\n"
        "Conduct forensic accounting audits with external reviewers."
    )
    proposals = [
        SkillMention(skill="Portuguese fluency", quote="in Portuguese"),
        SkillMention(skill="Catalan proficiency", quote="in Catalan"),
        SkillMention(skill="forensic accounting", quote="external reviewers"),
        SkillMention(skill="forensic accounting", quote="court proceedings"),
        SkillMention(skill="Spanish fluency", quote="in Portuguese"),
        SkillMention(skill="forensic accounting", quote="sic accounting"),
    ]
    result = ground_proposals(source, proposals)
    assert [item.skill for item in result] == ["Portuguese fluency"]
    assert "fluency in Portuguese" in result[0].quote and result[0].quote in source
    assert 3 <= len(result[0].quote.split()) <= 8
    assert (
        ground_proposals(
            "Requirements:\nForensic accounting",
            [SkillMention(skill="forensic accounting", quote="Forensic accounting")],
        )
        == []
    )


def test_concrete_duty_labels_and_non_skill_modifiers() -> None:
    source = (
        "Responsibilities:\nAudience research: Conduct field interviews and document observations.\n"
        "Workplace: Manage an enjoyable environment.\n"
        "Translate product, security, legal, and operations needs into concrete plans and measurable results.\n"
        "Drive meaningful partnerships with retail companies."
    )
    post = posting(source)
    proposals = [
        SkillMention(skill="legal", quote="security, legal, and operations needs"),
        SkillMention(skill="security", quote="product, security, legal, and operations"),
        SkillMention(skill="measurable results", quote="concrete plans and measurable results."),
        SkillMention(skill="retail companies", quote="partnerships with retail companies."),
    ]
    evidence = evidence_by_post([post], [SkillObservation(posting_id=post.id, skills=proposals)])
    assert [item.skill for item in evidence[post.id]] == ["Audience research"]
    assert evidence[post.id][0].quote in source
