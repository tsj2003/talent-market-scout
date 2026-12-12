"""Exercise passage selection without relying on named skills or a model."""

import pytest

from talent_scout.skills import qualification_passages, skill_options


@pytest.mark.parametrize(
    ("source", "required", "excluded"),
    [
        (
            "Who we are\nOur clients operate aircraft across the country.\n"
            "Essential duties\nInspect turbine blades using fluorescent penetrant inspection.\n"
            "Repair landing gear after unscheduled removals.\n"
            "Preferred qualifications\nExperience interpreting aircraft maintenance manuals.\n"
            "Total rewards:\nEmployees receive paid pilot training and travel discounts.",
            ("fluorescent penetrant inspection", "landing gear", "maintenance manuals"),
            ("Our clients", "paid pilot training"),
        ),
        (
            "About us We provide hospital staffing software. Your day-to-day: "
            "Coordinate investigational product accountability. - Reconcile pharmacy dispensing logs. "
            "Who you are: Familiarity with good clinical practice regulations. "
            "What we offer Manage your own annual wellness budget.",
            ("product accountability", "dispensing logs", "clinical practice"),
            ("hospital staffing", "wellness budget"),
        ),
        (
            "We build class-leading planning software. Verify incoming customs declarations. "
            "Schedule refrigerated dispatches with freight brokers. "
            "Experience with bonded warehouse procedures is required.",
            ("customs declarations", "refrigerated dispatches", "bonded warehouse"),
            ("planning software",),
        ),
    ],
)
def test_relevant_source_spans_survive_different_posting_formats(
    source: str, required: tuple[str, ...], excluded: tuple[str, ...]
) -> None:
    lines = qualification_passages(source)
    rendered = "\n".join(lines)
    assert all(line in source for line in lines)
    assert all(term in rendered for term in required)
    assert all(term not in rendered for term in excluded)


def test_long_sections_cover_multiple_parts_without_using_technology_keywords_as_priority() -> None:
    duties = [f"Inspect the condition of ferry component {i} during dry docking." for i in range(9)]
    requirements = [f"Demonstrated experience calibrating marine instrument {i} on shore." for i in range(9)]
    source = "Responsibilities:\n" + "\n".join(duties) + "\nQualifications:\n" + "\n".join(requirements)
    lines = qualification_passages(source, 490)
    assert len("\n".join(lines).encode("utf-8")) <= 490
    for group in (duties, requirements):
        assert all(any(line in lines for line in group[start : start + 3]) for start in (0, 3, 6))
    assert lines == qualification_passages(source, 490)


def test_multibyte_budget_preserves_whole_words_and_literal_source_text() -> None:
    source = "Qualifications:\n" + " ".join(["Expérience de contrôle métrologique"] * 25)
    for budget in (0, 10, 200, 500):
        lines = qualification_passages(source, budget)
        assert len("\n".join(lines).encode("utf-8")) <= budget
        assert len(lines) == len(set(lines))
        for line in lines:
            assert line in source and len(line.split()) >= 3
            assert set(line.split()) <= set(source.split())


def test_open_vocabulary_options_use_whole_source_phrases_for_distinct_occupations() -> None:
    descriptions = {
        "Inspect inlet valves for corrosion.\nResponsibilities:\n"
        "Calibrate optical interferometers with reference blades.\n"
        "Assess engine structural integrity against safety standards.\n"
        "Requirements:\nKnowledge of hydrostatic testing and fluid dynamics is required.": {
            "Inspect inlet valves",
            "Calibrate optical interferometers",
            "hydrostatic testing",
            "fluid dynamics",
        },
        "Responsibilities:\nCoordinate records retention and certify medical transport clearance.\n"
        "Experience with sterile field preparation and regulatory submissions.\n"
        "Shift scheduling skills are essential.": {
            "records retention",
            "sterile field preparation",
            "regulatory submissions",
            "Shift scheduling",
        },
    }
    for source, expected in descriptions.items():
        options = skill_options(source)
        assert expected <= {option.skill for option in options}
        assert all(option.quote in source and 3 <= len(option.quote.split()) <= 8 for option in options)
        assert len(options) == len({option.skill.casefold() for option in options}) <= 16


def test_negated_and_employer_phrases_stay_out_of_model_options() -> None:
    source = (
        "Qualifications:\nNo experience with titanium welding is required.\n"
        "Use metal thickness gauges to test pipeline integrity.\n"
        "About the Company\nManage customer commodity supply chains.\n"
        "Benefits available to employees\nManage a health stipend."
    )
    choices = skill_options(source)
    assert [option.skill for option in choices] == ["test pipeline integrity"]


def test_large_option_pool_is_bounded_and_can_be_resolved_after_reload() -> None:
    components = (
        "hydraulic cylinders",
        "stabilizer bearings",
        "fuel tanks",
        "brake assemblies",
        "pilot harnesses",
        "vertical fins",
        "drain fittings",
        "emergency slides",
        "cabin wiring",
        "rudder hinges",
        "navigation lights",
        "air filters",
        "flight instruments",
        "oxygen masks",
        "rotor blades",
        "blower motors",
        "electrical relays",
        "coolant lines",
        "wing spars",
    )
    lines = [f"Inspect {item} against the maintenance specification." for item in components]
    source = "Essential duties:\n" + "\n".join(lines)
    original = skill_options(source)
    assert len(original) == 16
    assert all(option.quote in source for option in original)
    assert [p.model_dump() for p in skill_options(source)] == [p.model_dump() for p in original]
